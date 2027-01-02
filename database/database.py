
import sqlite3
import os
from contextlib import contextmanager
from datetime import datetime, timezone

from core.config import DB_PATH
from core.job import _normalizar


def _garantir_pasta():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)


@contextmanager
def _conectar():
    _garantir_pasta()
    conn = sqlite3.connect(DB_PATH)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _garantir_coluna_chave_secundaria(conn):
    """Migração leve: bancos criados antes da dedup por empresa+título não
    têm essa coluna. ALTER TABLE ADD COLUMN é seguro rodar preservando dado
    existente.

    MEDIDO: a migração adicionava a coluna mas não preenchia o histórico —
    linha antiga ficava com chave_secundaria NULL pra sempre, já que
    salvar_vaga só grava esse valor em INSERT novo, nunca em UPDATE
    retroativo. Resultado real: 373 linhas NULL, 52 delas duplicata de
    outra linha (mesma empresa+título achada de novo por outra fonte) que
    ja_vista() não pegava — `WHERE chave_secundaria = ?` nunca bate contra
    NULL em SQL, então a vaga reaparecia como "nova" e notificava de novo.
    Backfill roda toda vez que iniciar_db() é chamado (idempotente — só
    tem linha NULL pra processar na primeira vez depois desse fix; depois
    disso salvar_vaga já preenche em toda inserção nova, então o SELECT
    abaixo volta vazio e o loop não faz nada).
    """
    colunas = [linha[1] for linha in conn.execute("PRAGMA table_info(vagas_vistas)")]
    if "chave_secundaria" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN chave_secundaria TEXT")

    linhas_nulas = conn.execute(
        "SELECT id, titulo, empresa FROM vagas_vistas WHERE chave_secundaria IS NULL"
    ).fetchall()
    for id_, titulo, empresa in linhas_nulas:
        chave = f"{_normalizar(empresa or '')}|{_normalizar(titulo or '')}"
        conn.execute(
            "UPDATE vagas_vistas SET chave_secundaria = ? WHERE id = ?",
            (chave, id_),
        )


def _garantir_coluna_publicado_em(conn):
    """Mesma lógica de migração leve acima, pra Job.publicado_em (data
    anunciada pela fonte). Precisa estar salva no banco, não só na
    notificação — é o que permite medir latência de verdade depois (tempo
    entre a fonte publicar e o JobRadar notificar), não só mostrar a data
    uma vez e esquecer."""
    colunas = [linha[1] for linha in conn.execute("PRAGMA table_info(vagas_vistas)")]
    if "publicado_em" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN publicado_em TEXT")


def _garantir_coluna_modalidade(conn):
    """Mesma lógica de migração leve, pra Job.modalidade (Remoto/Híbrido/
    Presencial como campo próprio, em vez de embutido no texto de local)."""
    colunas = [linha[1] for linha in conn.execute("PRAGMA table_info(vagas_vistas)")]
    if "modalidade" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN modalidade TEXT")


def _garantir_coluna_salario(conn):
    colunas = [linha[1] for linha in conn.execute("PRAGMA table_info(vagas_vistas)")]
    if "salario" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN salario TEXT")


def _garantir_coluna_tipo_contrato(conn):
    colunas = [linha[1] for linha in conn.execute("PRAGMA table_info(vagas_vistas)")]
    if "tipo_contrato" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN tipo_contrato TEXT")


def _garantir_colunas_digest(conn):
    """Migração leve pro digest ranqueado (ver main.py/_enviar_digest_diario
    e notifier/telegram.py/montar_digest): vaga com relevancia abaixo do
    limiar não notifica na hora, fica marcada digest_pendente=1 até entrar
    num digest enviado com sucesso — linha antiga (antes desta coluna
    existir) fica com digest_pendente NULL, que o WHERE digest_pendente = 1
    do digest simplesmente ignora (comportamento correto: vaga antiga já
    foi tratada de um jeito ou de outro antes desse recurso existir).

    `perfil`: sem isso não dá pra saber de qual perfil (brasil/
    internacional) veio cada linha pendente — o digest é por perfil, igual
    heartbeat e alerta de saúde já são. `exploratoria`: só pra render (ícone
    diferente na lista), não afeta a lógica de fila.
    """
    colunas = [linha[1] for linha in conn.execute("PRAGMA table_info(vagas_vistas)")]
    if "relevancia" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN relevancia INTEGER")
    if "perfil" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN perfil TEXT")
    if "digest_pendente" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN digest_pendente INTEGER")
    if "exploratoria" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN exploratoria INTEGER")


def _garantir_coluna_situacao(conn):
    """Migração leve: a tabela tinha 10 colunas e nenhuma dizia o que
    aconteceu DEPOIS de notificada — candidatou, descartou, chamou pra
    entrevista. O sistema encontra e notifica; o resto do funil (metade do
    trabalho de procurar vaga) ficava sem registro nenhum, só na cabeça de
    quem lê o Telegram.

    Valor livre (não é ENUM/CHECK) de propósito — 'nova' é só o ponto de
    partida, o vocabulário real (candidatei/descartei/entrevista/proposta...)
    é decidido por quem usa, não travado no schema. Toda vaga nova entra
    como 'nova' (ver salvar_vaga); linha existente antes desta coluna
    também vira 'nova' no backfill abaixo — sem isso ficaria NULL pra
    sempre, e um resumo tipo "o que ainda não teve retorno" (WHERE
    situacao = 'nova') simplesmente não encontraria as vagas antigas."""
    colunas = [linha[1] for linha in conn.execute("PRAGMA table_info(vagas_vistas)")]
    if "situacao" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN situacao TEXT")

    conn.execute("UPDATE vagas_vistas SET situacao = 'nova' WHERE situacao IS NULL")


def _garantir_coluna_feedback(conn):
    colunas = [linha[1] for linha in conn.execute("PRAGMA table_info(vagas_vistas)")]
    if "feedback" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN feedback TEXT")


def _garantir_colunas_oferta(conn):
    """Migração leve para categoria_oferta ('bico'|'permanente') e modalidade_verificada."""
    colunas = [linha[1] for linha in conn.execute("PRAGMA table_info(vagas_vistas)")]
    if "categoria_oferta" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN categoria_oferta TEXT")
    if "modalidade_verificada" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN modalidade_verificada INTEGER")

    conn.execute("""
        UPDATE vagas_vistas
        SET categoria_oferta = CASE
            WHEN lower(coalesce(site, '')) LIKE 'workana%'
              OR lower(coalesce(site, '')) LIKE '%99freelas%'
              OR lower(coalesce(site, '')) LIKE '%freelancer%'
              OR lower(coalesce(tipo_contrato, '')) LIKE '%freelance%'
              OR lower(coalesce(tipo_contrato, '')) LIKE '%contractor%'
              OR lower(coalesce(tipo_contrato, '')) LIKE '%prestação%'
              OR lower(coalesce(tipo_contrato, '')) LIKE '%pj%'
            THEN 'bico'
            ELSE 'permanente'
        END
        WHERE categoria_oferta IS NULL
    """)


def _garantir_colunas_funil(conn):
    """Migração leve para porte_empresa (Startup/PME) e timestamps de funil
    (candidatada_em e aceita_em) para cálculo do tempo médio de espera até o aceite."""
    colunas = [linha[1] for linha in conn.execute("PRAGMA table_info(vagas_vistas)")]
    if "porte_empresa" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN porte_empresa TEXT")
    if "candidatada_em" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN candidatada_em TEXT")
    if "aceita_em" not in colunas:
        conn.execute("ALTER TABLE vagas_vistas ADD COLUMN aceita_em TEXT")


class BancoVazioSuspeito(RuntimeError):
    """jobs.db já existia em disco (tinha conteúdo) mas a tabela veio vazia
    depois de iniciar_db() — não é primeiro uso, é banco perdido/corrompido/
    resetado. Ver iniciar_db()."""


def iniciar_db():
    # Precisa checar ANTES de conectar: sqlite3.connect() já cria um arquivo
    # vazio de 0 byte se o caminho não existir, o que destruiria o sinal que
    # queremos capturar (arquivo existia com conteúdo real vs. nunca existiu).
    arquivo_ja_existia = os.path.exists(DB_PATH) and os.path.getsize(DB_PATH) > 0

    with _conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vagas_vistas (
                id TEXT PRIMARY KEY,
                titulo TEXT,
                empresa TEXT,
                local TEXT,
                link TEXT,
                site TEXT,
                encontrada_em TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        _garantir_coluna_chave_secundaria(conn)
        _garantir_coluna_publicado_em(conn)
        _garantir_coluna_modalidade(conn)
        _garantir_coluna_salario(conn)
        _garantir_coluna_tipo_contrato(conn)
        _garantir_colunas_digest(conn)
        _garantir_coluna_situacao(conn)
        _garantir_coluna_feedback(conn)
        _garantir_colunas_oferta(conn)
        _garantir_colunas_funil(conn)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_vagas_digest_pendente "
            "ON vagas_vistas (perfil, digest_pendente)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_vagas_chave_secundaria "
            "ON vagas_vistas (chave_secundaria)"
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS metadados (
                chave TEXT PRIMARY KEY,
                valor TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mensagens_telegram (
                message_id INTEGER PRIMARY KEY,
                chat_id TEXT NOT NULL,
                enviada_em TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        total_vagas = conn.execute("SELECT COUNT(*) FROM vagas_vistas").fetchone()[0]

    # Se o arquivo já existia com conteúdo mas a tabela veio vazia, não é
    # primeiro uso — é banco sumido/corrompido/resetado (checkout falhou,
    # commit ruim, etc.). Se o ciclo seguisse normal, TODA vaga encontrada
    # bateria "não vista" e o sistema notificaria centenas de vagas antigas
    # de uma vez, de repente. Primeiro uso de verdade (arquivo nunca
    # existiu) não cai aqui — tabela vazia nesse caso é esperada.
    if arquivo_ja_existia and total_vagas == 0:
        raise BancoVazioSuspeito(
            f"{DB_PATH} já existia em disco (tinha conteúdo) mas a tabela "
            "vagas_vistas veio vazia — sinal de banco perdido, corrompido ou "
            "resetado, não de primeiro uso. Abortando antes de rodar "
            "qualquer busca, pra não notificar em massa vagas antigas como "
            "se fossem novas."
        )


def ja_vista(job) -> bool:
    """Recebe o Job inteiro (não só o id): precisa checar duas chaves.

    id = hash da URL (pega repost exato na mesma fonte). chave_secundaria =
    empresa+título normalizados (pega a MESMA vaga publicada em fontes
    diferentes, com URL diferente em cada uma — ver Job.chave_secundaria).
    """
    with _conectar() as conn:
        empresa_norm = _normalizar(job.empresa or "")
        empresa_valida = empresa_norm not in ("", "nao informado", "confidencial", "empresa confidencial")
        if empresa_valida:
            cursor = conn.execute(
                "SELECT 1 FROM vagas_vistas WHERE id = ? OR chave_secundaria = ? LIMIT 1",
                (job.id, job.chave_secundaria),
            )
        else:
            cursor = conn.execute(
                "SELECT 1 FROM vagas_vistas WHERE id = ? LIMIT 1",
                (job.id,),
            )
        return cursor.fetchone() is not None


def obter_metadado(chave: str) -> str | None:
    with _conectar() as conn:
        cursor = conn.execute("SELECT valor FROM metadados WHERE chave = ?", (chave,))
        linha = cursor.fetchone()
        return linha[0] if linha else None


def definir_metadado(chave: str, valor: str):
    with _conectar() as conn:
        conn.execute(
            "INSERT INTO metadados (chave, valor) VALUES (?, ?) "
            "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
            (chave, valor),
        )


def salvar_vaga(job, perfil_chave: str = "", digest_pendente: bool = False, exploratoria: bool = False):
    """Persiste a vaga no banco de dedup e fila do digest."""
    categoria = getattr(job, "categoria_oferta", "") or (
        "bico" if getattr(job, "e_prestacao_servico", False) else "permanente"
    )
    mod_verificada = int(bool(getattr(job, "modalidade_verificada", False)))
    porte = getattr(job, "porte_empresa", "") or ("Startup" if getattr(job, "eh_startup", False) else "")
    with _conectar() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO vagas_vistas
                (id, titulo, empresa, local, link, site, chave_secundaria, publicado_em,
                 modalidade, salario, tipo_contrato, relevancia, perfil, digest_pendente,
                 exploratoria, situacao, categoria_oferta, modalidade_verificada, porte_empresa)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job.id, job.titulo, job.empresa, job.local, job.link, job.site,
                job.chave_secundaria, job.publicado_em, job.modalidade, job.salario,
                job.tipo_contrato, job.relevancia, perfil_chave, int(digest_pendente),
                int(exploratoria), "nova", categoria, mod_verificada, porte,
            ),
        )


def _agora_iso_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _parse_data_utc(texto: str | None) -> datetime | None:
    if not texto:
        return None
    try:
        dt = datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def registrar_candidatura(id_ou_link: str, quando_iso: str | None = None) -> bool:
    """Marca vaga como 'candidatei' e registra timestamp de candidatura se ainda não houver."""
    agora = quando_iso or _agora_iso_utc()
    with _conectar() as conn:
        cur = conn.execute(
            """
            UPDATE vagas_vistas
            SET situacao = 'candidatei',
                candidatada_em = coalesce(candidatada_em, ?)
            WHERE id = ? OR link = ?
            """,
            (agora, id_ou_link, id_ou_link),
        )
        return cur.rowcount > 0


def registrar_aceite(id_ou_link: str, quando_iso: str | None = None) -> float | None:
    """Marca vaga como 'aceite', grava timestamp e retorna os dias de espera medidos."""
    agora = quando_iso or _agora_iso_utc()
    dt_aceite = _parse_data_utc(agora) or datetime.now(timezone.utc)
    with _conectar() as conn:
        linha = conn.execute(
            "SELECT id, candidatada_em, encontrada_em FROM vagas_vistas WHERE id = ? OR link = ? LIMIT 1",
            (id_ou_link, id_ou_link),
        ).fetchone()
        if not linha:
            return None

        job_id, candidatada_em, encontrada_em = linha
        inicio_str = candidatada_em or encontrada_em or agora
        conn.execute(
            """
            UPDATE vagas_vistas
            SET situacao = 'aceite',
                candidatada_em = coalesce(candidatada_em, ?),
                aceita_em = ?
            WHERE id = ?
            """,
            (inicio_str, agora, job_id),
        )

    dt_inicio = _parse_data_utc(inicio_str)
    if dt_inicio is None:
        return 0.0
    return max(0.0, (dt_aceite - dt_inicio).total_seconds() / 86400.0)


def obter_estatisticas_espera(empresa: str | None = None) -> dict:
    """Calcula o tempo médio real de espera (em dias) até o aceite da posição,
    com segmentação geral, PJ/Startups, empresa específica e candidaturas em aberto."""
    vazio = {
        "geral_media_dias": None,
        "geral_amostras": 0,
        "pj_media_dias": None,
        "pj_amostras": 0,
        "empresa_media_dias": None,
        "empresa_amostras": 0,
        "em_aberto_media_dias": None,
        "em_aberto_count": 0,
        "por_empresa": [],
    }
    try:
        with _conectar() as conn:
            colunas = {linha[1] for linha in conn.execute("PRAGMA table_info(vagas_vistas)")}
            if "aceita_em" not in colunas:
                return vazio
            aceitas = conn.execute(
                """
                SELECT empresa, categoria_oferta, tipo_contrato, porte_empresa,
                       candidatada_em, encontrada_em, aceita_em
                FROM vagas_vistas
                WHERE aceita_em IS NOT NULL
                """
            ).fetchall()
            abertas = conn.execute(
                """
                SELECT candidatada_em, encontrada_em
                FROM vagas_vistas
                WHERE situacao = 'candidatei' AND aceita_em IS NULL
                """
            ).fetchall()
    except sqlite3.Error:
        return vazio

    empresa_alvo_norm = _normalizar(empresa or "")
    empresa_alvo_valida = empresa_alvo_norm not in (
        "", "nao informado", "confidencial", "empresa confidencial", "cliente workana", "cliente 99freelas"
    )

    dias_geral: list[float] = []
    dias_pj: list[float] = []
    dias_empresa: list[float] = []
    agrupado_empresas: dict[str, tuple[str, list[float]]] = {}

    for emp, cat, contrato, porte, cand_em, enc_em, ac_em in aceitas:
        dt_ac = _parse_data_utc(ac_em)
        dt_ini = _parse_data_utc(cand_em or enc_em)
        if dt_ac is None or dt_ini is None:
            continue
        dias = max(0.0, (dt_ac - dt_ini).total_seconds() / 86400.0)
        dias_geral.append(dias)

        contrato_norm = _normalizar(contrato or "")
        porte_norm = _normalizar(porte or "")
        eh_pj_startup = (
            cat == "bico"
            or "pj" in contrato_norm
            or "freelance" in contrato_norm
            or "contractor" in contrato_norm
            or "prestacao" in contrato_norm
            or "startup" in porte_norm
        )
        if eh_pj_startup:
            dias_pj.append(dias)

        emp_norm = _normalizar(emp or "")
        if emp_norm not in ("", "nao informado", "confidencial", "empresa confidencial"):
            if emp_norm not in agrupado_empresas:
                agrupado_empresas[emp_norm] = (emp, [])
            agrupado_empresas[emp_norm][1].append(dias)
            if empresa_alvo_valida and emp_norm == empresa_alvo_norm:
                dias_empresa.append(dias)

    agora = datetime.now(timezone.utc)
    dias_abertas: list[float] = []
    for cand_em, enc_em in abertas:
        dt_ini = _parse_data_utc(cand_em or enc_em)
        if dt_ini is not None:
            dias_abertas.append(max(0.0, (agora - dt_ini).total_seconds() / 86400.0))

    por_empresa = sorted(
        [(nome, sum(vals) / len(vals), len(vals)) for nome, vals in agrupado_empresas.values()],
        key=lambda item: (-item[2], item[1]),
    )[:5]

    return {
        "geral_media_dias": (sum(dias_geral) / len(dias_geral)) if dias_geral else None,
        "geral_amostras": len(dias_geral),
        "pj_media_dias": (sum(dias_pj) / len(dias_pj)) if dias_pj else None,
        "pj_amostras": len(dias_pj),
        "empresa_media_dias": (sum(dias_empresa) / len(dias_empresa)) if dias_empresa else None,
        "empresa_amostras": len(dias_empresa),
        "em_aberto_media_dias": (sum(dias_abertas) / len(dias_abertas)) if dias_abertas else None,
        "em_aberto_count": len(dias_abertas),
        "por_empresa": por_empresa,
    }


def definir_situacao(id_ou_link: str, situacao: str):
    """Atualiza a situação de UMA vaga (nova/candidatei/descartei/
    entrevista/o que quiser — valor livre, ver _garantir_coluna_situacao).
    Aceita id (hash usado como chave primária) ou link exato — o link é o
    que sobra de mais fácil de copiar da notificação do Telegram, então
    aceitar os dois evita ter que ir atrás do id manualmente."""
    with _conectar() as conn:
        conn.execute(
            "UPDATE vagas_vistas SET situacao = ? WHERE id = ? OR link = ?",
            (situacao, id_ou_link, id_ou_link),
        )


def definir_feedback(job_id: str, feedback: str):
    """Grava a reação 👍/👎 do botão inline (ver processar_feedback_pendente
    em notifier/telegram.py) — 'positivo'/'negativo'. Só por id (não por
    link, diferente de definir_situacao): o callback_data do botão sempre
    carrega o id, nunca o link inteiro (custaria mais dos 64 bytes que o
    Telegram permite em callback_data)."""
    with _conectar() as conn:
        conn.execute(
            "UPDATE vagas_vistas SET feedback = ? WHERE id = ?",
            (feedback, job_id),
        )


def obter_vagas_pendentes_digest(perfil_chave: str) -> list[tuple]:
    """Vagas salvas com digest_pendente=1 pra esse perfil, da mais
    relevante pra menos — ver _enviar_digest_diario em main.py. Pode
    acumular de mais de um ciclo (a cada 3h) até bater o horário do envio,
    e também sobrevive se o envio de um dia falhar (Telegram fora do ar):
    fica pendente e entra no digest seguinte, nunca é descartada."""
    with _conectar() as conn:
        cursor = conn.execute(
            """
            SELECT titulo, empresa, link, relevancia, exploratoria
            FROM vagas_vistas
            WHERE perfil = ? AND digest_pendente = 1
            ORDER BY relevancia DESC, encontrada_em ASC
            """,
            (perfil_chave,),
        )
        return cursor.fetchall()


def marcar_digest_enviado(perfil_chave: str):
    """Marca pendências de digest do perfil como enviadas."""
    with _conectar() as conn:
        conn.execute(
            "UPDATE vagas_vistas SET digest_pendente = 0 WHERE perfil = ? AND digest_pendente = 1",
            (perfil_chave,),
        )


def obter_top_vagas_ultimas_24h(
    limite: int = 10,
    temperatura_minima: int = 45,
    perfil_chave: str | None = None,
) -> dict[str, list[tuple]]:
    """Retorna o Top N de ofertas das últimas 24h (maiores temperaturas),
    segmentado em 'permanente' e 'bico', garantindo presença das duas
    seções quando houver bicos elegíveis no período."""
    filtro_perfil = "AND perfil = ?" if perfil_chave else ""
    params_base = (temperatura_minima,) + ((perfil_chave,) if perfil_chave else ())

    sql = f"""
        SELECT titulo, empresa, link, relevancia, exploratoria,
               coalesce(categoria_oferta, 'permanente') AS categoria_oferta,
               coalesce(modalidade, '') AS modalidade,
               coalesce(modalidade_verificada, 0) AS modalidade_verificada,
               coalesce(salario, '') AS salario,
               site,
               coalesce(perfil, '') AS perfil
        FROM vagas_vistas
        WHERE encontrada_em >= datetime('now', '-24 hours')
          AND coalesce(relevancia, 0) >= ?
          {filtro_perfil}
        ORDER BY relevancia DESC, encontrada_em DESC
    """
    with _conectar() as conn:
        linhas = conn.execute(sql, params_base).fetchall()

    permanentes = [l for l in linhas if l[5] != "bico"]
    bicos = [l for l in linhas if l[5] == "bico"]

    # Top N total combinando permanentes e bicos; reserva até 3 vagas para
    # bicos quando existirem ambos os tipos, preservando sempre ordenação por temperatura.
    if permanentes and bicos:
        qtd_bicos = min(len(bicos), max(3, limite - len(permanentes)))
        qtd_perm = min(len(permanentes), limite - qtd_bicos)
        if qtd_perm + qtd_bicos < limite:
            qtd_bicos = min(len(bicos), limite - qtd_perm)
        selecionadas_perm = permanentes[:qtd_perm]
        selecionadas_bico = bicos[:qtd_bicos]
    else:
        selecionadas_perm = permanentes[:limite]
        selecionadas_bico = bicos[:limite]

    return {
        "permanente": selecionadas_perm,
        "bico": selecionadas_bico,
    }


def registrar_mensagem_telegram(message_id: int, chat_id: str):
    """Armazena o message_id enviado pelo bot para permitir limpeza periódica."""
    with _conectar() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO mensagens_telegram (message_id, chat_id) VALUES (?, ?)",
            (int(message_id), str(chat_id)),
        )


def obter_mensagens_telegram(chat_id: str | None = None) -> list[tuple[int, str, str]]:
    """Lista todas as mensagens registradas no banco para limpeza no Telegram."""
    with _conectar() as conn:
        if chat_id:
            return conn.execute(
                "SELECT message_id, chat_id, enviada_em FROM mensagens_telegram WHERE chat_id = ? ORDER BY message_id ASC",
                (str(chat_id),),
            ).fetchall()
        return conn.execute(
            "SELECT message_id, chat_id, enviada_em FROM mensagens_telegram ORDER BY message_id ASC"
        ).fetchall()


def remover_mensagens_telegram(message_ids: list[int]):
    """Remove do histórico local os IDs já deletados ou expirados."""
    if not message_ids:
        return
    placeholders = ",".join("?" for _ in message_ids)
    with _conectar() as conn:
        conn.execute(
            f"DELETE FROM mensagens_telegram WHERE message_id IN ({placeholders})",
            [int(mid) for mid in message_ids],
        )
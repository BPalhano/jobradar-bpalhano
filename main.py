import argparse
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone

from core.config import (
    DIGEST_HORA_UTC,
    DIGEST_MANHA_BRT,
    DIGEST_NOITE_BRT,
    INTERVALO_MINUTOS,
    LIMIAR_BICO_IMEDIATO,
    LIMIAR_TEMPERATURA_MINIMA,
    LIMPAR_CHAT_DIAS,
)
from core.job import _normalizar
from core.logger import get_logger
from core.perfis import FREQUENCIA_ALTA, PERFIS, Perfil
from database.database import (
    BancoVazioSuspeito,
    definir_metadado,
    iniciar_db,
    ja_vista,
    marcar_digest_enviado,
    obter_estatisticas_espera,
    obter_metadado,
    obter_top_vagas_ultimas_24h,
    obter_vagas_pendentes_digest,
    salvar_vaga,
)
from notifier.telegram import (
    enviar_digest,
    enviar_digest_24h,
    enviar_mensagem,
    limpar_chat_telegram,
    notificar_vaga,
    notificar_vaga_exploratoria,
    processar_feedback_pendente,
)
from scrapers.linkedin import verificar_detalhe_linkedin
from utils.filtro import filtrar_vagas

logger = get_logger()

_FUSO_BRT = timezone(timedelta(hours=-3))
_MAX_VERIFICACOES_LINKEDIN_CICLO = 25


def _fontes_baixa_frequencia_ja_rodaram_hoje(perfil: Perfil) -> bool:
    chave = f"baixa_frequencia_ultimo_dia_{perfil.chave}"
    return obter_metadado(chave) == datetime.now(timezone.utc).date().isoformat()


def _construir_scrapers(perfil: Perfil, termos_busca: list[str]):
    rodar_baixa_frequencia = not _fontes_baixa_frequencia_ja_rodaram_hoje(perfil)

    scrapers = [
        definicao.classe(
            termos_busca=(
                definicao.termos_override
                if definicao.termos_override is not None
                else termos_busca
            ),
            **definicao.kwargs_extras,
        )
        for definicao in perfil.definicao_scrapers
        if definicao.frequencia == FREQUENCIA_ALTA or rodar_baixa_frequencia
    ]

    if rodar_baixa_frequencia:
        definir_metadado(
            f"baixa_frequencia_ultimo_dia_{perfil.chave}",
            datetime.now(timezone.utc).date().isoformat(),
        )

    return scrapers


def _proximo_bloco_termos(perfil: Perfil) -> list[str]:
    total = len(perfil.termos_busca)
    if total == 0:
        return []

    tamanho_bloco = min(perfil.termos_por_ciclo, total)

    chave_offset = f"termos_offset_{perfil.chave}"
    offset_salvo = obter_metadado(chave_offset)
    offset = int(offset_salvo) % total if offset_salvo else 0

    bloco = [perfil.termos_busca[(offset + i) % total] for i in range(tamanho_bloco)]
    definir_metadado(chave_offset, str((offset + tamanho_bloco) % total))
    return bloco


def _texto_resumo_espera_curto() -> str:
    stats = obter_estatisticas_espera()
    partes: list[str] = []
    if stats["geral_amostras"] > 0 and stats["geral_media_dias"] is not None:
        partes.append(
            f"Espera média p/ aceite: ~{stats['geral_media_dias']:.1f} dia(s) (n={stats['geral_amostras']})"
        )
    if stats["pj_amostras"] > 0 and stats["pj_media_dias"] is not None:
        partes.append(f"PJ/Startups: ~{stats['pj_media_dias']:.1f} dia(s) (n={stats['pj_amostras']})")
    if stats["em_aberto_count"] > 0 and stats["em_aberto_media_dias"] is not None:
        partes.append(
            f"{stats['em_aberto_count']} candidatura(s) aguardando (~{stats['em_aberto_media_dias']:.1f} dia(s))"
        )
    return " · ".join(partes)


def _enviar_heartbeat_diario(
    perfil: Perfil, total_novas: int, scrapers_com_problema: list[str], total_fontes: int
):
    chave = f"heartbeat_ultimo_dia_{perfil.chave}"
    hoje_utc = datetime.now(timezone.utc).date().isoformat()
    if obter_metadado(chave) == hoje_utc:
        return

    hora_brt = datetime.now(_FUSO_BRT).strftime("%H:%M BRT")
    if scrapers_com_problema:
        status = f"{len(scrapers_com_problema)}/{total_fontes} fonte(s) com problema"
    else:
        status = "todas as fontes ok"

    resumo_espera = _texto_resumo_espera_curto()
    bloco_espera = f"\n⏱️ {resumo_espera}\n" if resumo_espera else "\n"

    enviar_mensagem(
        f"💓 <b>JobRadar {perfil.nome} ativo</b>\n\n"
        f"Confirmação diária: o ciclo rodou agora ({hora_brt}, {status}). "
        f"{total_novas} vaga(s) nova(s) neste ciclo.{bloco_espera}\n"
        "Se essa mensagem parar de chegar, o workflow parou de rodar — "
        "não que faltou vaga."
    )
    definir_metadado(chave, hoje_utc)


def _slot_digest_atual(agora_brt: datetime) -> tuple[str, str] | None:
    """Determina qual janela de digest está aberta no horário BRT atual:
    - 'manha': 08:30–19:29 BRT
    - 'noite': >= 19:30 BRT
    Retorna (chave_slot, titulo_periodo) ou None se ainda antes de 08:30 BRT.
    """
    minutos_atuais = agora_brt.hour * 60 + agora_brt.minute
    minutos_manha = DIGEST_MANHA_BRT[0] * 60 + DIGEST_MANHA_BRT[1]
    minutos_noite = DIGEST_NOITE_BRT[0] * 60 + DIGEST_NOITE_BRT[1]

    if minutos_atuais >= minutos_noite:
        return "noite", "Digest Fim do Dia (19h30)"
    if minutos_atuais >= minutos_manha:
        return "manha", "Digest da Manhã (08h30)"
    return None


def _enviar_digest_24h():
    """Envia até 2 digests por dia em BRT (08h30 e 19h30) com o Top 10 das
    últimas 24h dividido em Vagas Permanentes e Bicos & Projetos."""
    agora_brt = datetime.now(_FUSO_BRT)
    slot_info = _slot_digest_atual(agora_brt)
    if slot_info is None:
        return

    slot, titulo_periodo = slot_info
    hoje_brt = agora_brt.date().isoformat()
    chave = f"digest_{slot}_ultimo_dia"
    if obter_metadado(chave) == hoje_brt:
        return

    top = obter_top_vagas_ultimas_24h(limite=10, temperatura_minima=LIMIAR_TEMPERATURA_MINIMA)
    permanentes = top.get("permanente") or []
    bicos = top.get("bico") or []

    if not permanentes and not bicos:
        definir_metadado(chave, hoje_brt)
        return

    kwargs_digest = {"titulo_periodo": titulo_periodo}
    resumo_espera = _texto_resumo_espera_curto()
    if resumo_espera:
        kwargs_digest["resumo_espera"] = resumo_espera

    if enviar_digest_24h(permanentes, bicos, **kwargs_digest):
        definir_metadado(chave, hoje_brt)
        logger.info(
            f"[Digest 24h] {titulo_periodo} enviado: "
            f"{len(permanentes)} permanente(s) + {len(bicos)} bico(s)."
        )
    else:
        logger.warning(
            f"[Digest 24h] Falha ao enviar {titulo_periodo} — tenta novamente no próximo ciclo."
        )


def _enviar_digest_diario(perfil: Perfil):
    """Compatibilidade para disparo legado por perfil (usado em testes)."""
    chave = f"digest_ultimo_dia_{perfil.chave}"
    agora = datetime.now(timezone.utc)
    hoje = agora.date()

    if obter_metadado(chave) == hoje.isoformat():
        return
    if agora.hour < DIGEST_HORA_UTC:
        return

    vagas_pendentes = obter_vagas_pendentes_digest(perfil.chave)
    if not vagas_pendentes:
        definir_metadado(chave, hoje.isoformat())
        return

    if enviar_digest(vagas_pendentes, perfil.nome):
        marcar_digest_enviado(perfil.chave)
        definir_metadado(chave, hoje.isoformat())
        logger.info(f"[{perfil.nome}] Digest diário enviado: {len(vagas_pendentes)} vaga(s).")
    else:
        logger.warning(
            f"[{perfil.nome}] Falha ao enviar digest diário ({len(vagas_pendentes)} vaga(s) "
            "pendentes) - tenta de novo no próximo ciclo."
        )


def _verificar_limpeza_chat_30_dias():
    """Executa limpeza automática do chat do Telegram a cada LIMPAR_CHAT_DIAS dias."""
    chave = "limpeza_chat_ultima_data"
    hoje = datetime.now(timezone.utc).date()
    ultima_str = obter_metadado(chave)
    if not ultima_str:
        definir_metadado(chave, hoje.isoformat())
        return

    try:
        ultima = date.fromisoformat(ultima_str)
    except ValueError:
        definir_metadado(chave, hoje.isoformat())
        return

    if (hoje - ultima).days >= LIMPAR_CHAT_DIAS:
        res = limpar_chat_telegram()
        definir_metadado(chave, hoje.isoformat())
        logger.info(
            f"[Telegram] Limpeza periódica ({LIMPAR_CHAT_DIAS}d): "
            f"{res['deletadas']} apagada(s), {res['expiradas']} expirada(s)."
        )


def _processar_candidata(
    vaga,
    regras,
    perfil: Perfil,
    exploratoria: bool,
    vistos_ids: set[str],
    vistos_chaves: set[str],
    estado_linkedin: dict,
) -> bool:
    """Dedup, verificação de detalhe do LinkedIn, roteamento por temperatura e
    envio imediato apenas para bicos. Retorna True se contabilizada como nova."""
    empresa_norm = _normalizar(vaga.empresa or "")
    empresa_valida = empresa_norm not in ("", "nao informado", "confidencial", "empresa confidencial")

    if vaga.id in vistos_ids:
        return False
    if empresa_valida and vaga.chave_secundaria in vistos_chaves:
        return False
    if ja_vista(vaga):
        vistos_ids.add(vaga.id)
        if empresa_valida:
            vistos_chaves.add(vaga.chave_secundaria)
        return False

    # Verifica o detalhe real de vagas LinkedIn candidatas antes de salvar/notificar
    # para barrar falsos "Remoto" (f_WT=2) que na descrição são Híbrido/Presencial.
    if (
        vaga.site.startswith("LinkedIn")
        and not vaga.modalidade_verificada
        and not estado_linkedin["rate_limited"]
        and estado_linkedin["verificacoes"] < _MAX_VERIFICACOES_LINKEDIN_CICLO
    ):
        status = verificar_detalhe_linkedin(vaga)
        estado_linkedin["verificacoes"] += 1
        if status == "rate_limit":
            estado_linkedin["rate_limited"] = True
        else:
            time.sleep(1.0)

        if not vaga.combina_com(regras):
            logger.info(
                f"[{perfil.nome}] Descartada após verificação de detalhe "
                f"({vaga.modalidade or 'Sem modalidade'}): {vaga.titulo}"
            )
            return False

        temp = vaga.calcular_temperatura(regras)
        vaga.temperatura_detalhe = temp
        vaga.relevancia = temp.score
        vaga.motivo = vaga.motivo_aprovacao(regras)

    vistos_ids.add(vaga.id)
    if empresa_valida:
        vistos_chaves.add(vaga.chave_secundaria)

    # Oferta fria (< 45/100): arquiva silenciosamente no banco para não reprocessar.
    if vaga.relevancia < LIMIAR_TEMPERATURA_MINIMA:
        salvar_vaga(vaga, perfil_chave=perfil.chave, digest_pendente=False, exploratoria=exploratoria)
        return False

    # Regra de notificação imediata: apenas BICOS notificam na hora durante o ciclo;
    # posições permanentes são salvas para os digests de 08h30 e 19h30 BRT.
    if vaga.categoria_oferta == "bico":
        if vaga.relevancia >= LIMIAR_BICO_IMEDIATO and not vaga.publicacao_antiga:
            enviou = notificar_vaga_exploratoria(vaga) if exploratoria else notificar_vaga(vaga)
            if not enviou:
                logger.warning(
                    f"[{perfil.nome}] Falha ao notificar bico '{vaga.titulo}' - "
                    "não salvo, tenta no próximo ciclo."
                )
                return False
            logger.info(f"[{perfil.nome}] Novo bico ({vaga.relevancia}/100): {vaga.titulo} - {vaga.empresa}")
        else:
            logger.info(f"[{perfil.nome}] Bico salvo p/ digest ({vaga.relevancia}/100): {vaga.titulo}")
        salvar_vaga(vaga, perfil_chave=perfil.chave, digest_pendente=True, exploratoria=exploratoria)
    else:
        salvar_vaga(vaga, perfil_chave=perfil.chave, digest_pendente=True, exploratoria=exploratoria)
        logger.info(
            f"[{perfil.nome}] Nova posição salva p/ digest ({vaga.relevancia}/100): "
            f"{vaga.titulo} - {vaga.empresa}"
        )

    return True


def ciclo_de_busca(perfil: Perfil):
    total_novas = 0
    total_brutas = 0
    total_filtradas = 0
    scrapers_com_problema = []
    descartes_escopo_ciclo: Counter = Counter()

    termos_do_ciclo = _proximo_bloco_termos(perfil)
    logger.info(
        f"[{perfil.nome}] Bloco de termos deste ciclo: {len(termos_do_ciclo)}/"
        f"{len(perfil.termos_busca)} — {', '.join(termos_do_ciclo)}"
    )
    scrapers = _construir_scrapers(perfil, termos_do_ciclo)

    vistos_no_ciclo_ids: set[str] = set()
    vistos_no_ciclo_chaves: set[str] = set()
    estado_linkedin = {"verificacoes": 0, "rate_limited": False}

    with ThreadPoolExecutor(max_workers=perfil.max_scrapers_concorrentes) as executor:
        futures = {executor.submit(scraper.buscar_vagas): scraper for scraper in scrapers}

        for future in as_completed(futures):
            scraper = futures[future]
            nome = scraper.__class__.__name__

            try:
                vagas = future.result()
            except Exception as e:
                logger.error(f"[{perfil.nome}] Erro no scraper {nome}: {e}")
                scrapers_com_problema.append(nome)
                continue

            if not vagas:
                logger.warning(f"[{perfil.nome}] {nome} não retornou nenhuma vaga bruta neste ciclo.")
                scrapers_com_problema.append(nome)
                continue

            total_brutas += len(vagas)
            vagas_filtradas, descartes = filtrar_vagas(vagas, perfil.regras)
            descartes_escopo_ciclo.update(descartes)

            vagas_secundarias = []
            if perfil.eixo_secundario_ativo and perfil.regras_eixo_secundario is not None:
                ids_filtradas = {v.id for v in vagas_filtradas}
                candidatas, descartes_secundario = filtrar_vagas(vagas, perfil.regras_eixo_secundario)
                descartes_escopo_ciclo.update(descartes_secundario)
                vagas_secundarias = [v for v in candidatas if v.id not in ids_filtradas]

            total_filtradas += len(vagas_filtradas) + len(vagas_secundarias)

            novas_da_fonte = 0
            for vaga in vagas_filtradas:
                if _processar_candidata(
                    vaga, perfil.regras, perfil, False,
                    vistos_no_ciclo_ids, vistos_no_ciclo_chaves, estado_linkedin,
                ):
                    total_novas += 1
                    novas_da_fonte += 1

            for vaga in vagas_secundarias:
                if _processar_candidata(
                    vaga, perfil.regras_eixo_secundario, perfil, True,
                    vistos_no_ciclo_ids, vistos_no_ciclo_chaves, estado_linkedin,
                ):
                    total_novas += 1
                    novas_da_fonte += 1

            logger.info(
                f"[{perfil.nome}][{nome}] Funil: {len(vagas)} brutas → "
                f"{len(vagas_filtradas) + len(vagas_secundarias)} filtradas → {novas_da_fonte} novas"
            )

    logger.info(
        f"[{perfil.nome}] Ciclo concluído: {total_brutas} brutas → {total_filtradas} filtradas → "
        f"{total_novas} nova(s)."
    )

    if descartes_escopo_ciclo:
        detalhe = "; ".join(
            f"{escopo} ({n})" for escopo, n in descartes_escopo_ciclo.most_common()
        )
        logger.info(f"[{perfil.nome}] Descarte por escopo: {detalhe}")

    if scrapers and len(scrapers_com_problema) >= len(scrapers) / 2:
        enviar_mensagem(
            f"⚠️ <b>JobRadar {perfil.nome} com problema</b>\n\n"
            f"{len(scrapers_com_problema)}/{len(scrapers)} fontes falharam ou voltaram "
            f"vazias neste ciclo: {', '.join(scrapers_com_problema)}.\n\n"
            "Vale checar o log do GitHub Actions."
        )

    _enviar_heartbeat_diario(perfil, total_novas, scrapers_com_problema, len(scrapers))
    return total_novas


def _rodar_um_ciclo_de_cada(perfis: list[Perfil]) -> int:
    processar_feedback_pendente()
    total_geral_novas = 0

    for perfil in perfis:
        print(f"\n{'=' * 50}")
        print(f"PERFIL: {perfil.nome.upper()}")
        print("=" * 50)

        print("\nPalavras monitoradas:")
        for palavra in perfil.palavras_monitoradas:
            print(f"• {palavra}")

        if perfil.paises_pesquisados:
            print("\nPaíses pesquisados:")
            for pais in perfil.paises_pesquisados:
                print(f"• {pais}")

        novas = ciclo_de_busca(perfil)
        total_geral_novas += (novas or 0)

    _enviar_digest_24h()
    _verificar_limpeza_chat_30_dias()
    return total_geral_novas


def main():
    parser = argparse.ArgumentParser(description="JobRadar - monitor de vagas")
    parser.add_argument(
        "--perfil",
        nargs="+",
        choices=sorted(PERFIS.keys()),
        help=(
            "Qual(is) mercado(s) rodar nesta execução — 'brasil', 'internacional', "
            "ou os dois (--perfil brasil internacional)."
        ),
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Roda um único ciclo de busca (de cada perfil selecionado) e encerra.",
    )
    parser.add_argument(
        "--avisar-ciclo",
        action="store_true",
        help="Envia mensagem no Telegram de início e encerramento da varredura deste ciclo.",
    )
    parser.add_argument(
        "--limpar-chat",
        action="store_true",
        help="Limpa imediatamente as mensagens enviadas pelo bot no chat do Telegram.",
    )
    args = parser.parse_args()

    try:
        iniciar_db()
    except BancoVazioSuspeito as e:
        logger.error(str(e))
        enviar_mensagem(f"🛑 <b>JobRadar abortado</b>\n\n{e}")
        sys.exit(1)

    if args.limpar_chat:
        res = limpar_chat_telegram()
        definir_metadado("limpeza_chat_ultima_data", datetime.now(timezone.utc).date().isoformat())
        print(f"Limpeza concluída: {res}")
        if not args.perfil:
            return

    if not args.perfil:
        parser.error("Informe --perfil (ex: --perfil internacional brasil) ou --limpar-chat.")

    perfis_selecionados = [PERFIS[chave] for chave in args.perfil]

    if not args.once:
        print(f"\nIntervalo de checagem: {INTERVALO_MINUTOS} min\n")

    if args.once:
        if args.avisar_ciclo:
            enviar_mensagem(
                "🔎 <b>JobRadar:</b> Iniciando varredura de vagas...\n"
                "Varrendo fontes de Sistemas Embarcados, Firmware, C++, Telecom, Python e IA."
            )
        total_novas = _rodar_um_ciclo_de_cada(perfis_selecionados)
        if args.avisar_ciclo:
            if total_novas > 0:
                enviar_mensagem(
                    f"🏁 <b>JobRadar:</b> Varredura concluída. <b>{total_novas}</b> nova(s) oferta(s) salva(s).\n"
                    "Bicos enviados na hora; posições organizadas nos digests das 08h30 e 19h30 BRT."
                )
            else:
                enviar_mensagem(
                    "🏁 <b>JobRadar:</b> Varredura concluída. Nenhuma nova oferta neste ciclo."
                )
        return

    enviar_mensagem(
        "⚡ <b>JobRadar iniciado!</b>\n\n"
        "Realizando leitura e classificação de temperatura das vagas e bicos..."
    )

    while True:
        _rodar_um_ciclo_de_cada(perfis_selecionados)
        logger.info(f"Aguardando {INTERVALO_MINUTOS} minutos até a próxima checagem...")
        time.sleep(INTERVALO_MINUTOS * 60)


if __name__ == "__main__":
    main()

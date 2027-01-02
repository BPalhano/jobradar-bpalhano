import html
import json
import re

import requests

from core.config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
from core.job import _contem_termo, _normalizar
from core.logger import get_logger
from database.database import (
    definir_feedback,
    definir_metadado,
    obter_estatisticas_espera,
    obter_mensagens_telegram,
    obter_metadado,
    registrar_aceite,
    registrar_candidatura,
    registrar_mensagem_telegram,
    remover_mensagens_telegram,
)

logger = get_logger()


def enviar_mensagem(texto: str, reply_markup: dict | None = None) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("Telegram não configurado (token/chat_id ausentes no .env). Pulando envio.")
        return False

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"

    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": texto,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }
    if reply_markup is not None:
        payload["reply_markup"] = json.dumps(reply_markup)

    try:
        resposta = requests.post(url, data=payload, timeout=10)
        resposta.raise_for_status()
        try:
            corpo = resposta.json()
            msg_id = ((corpo or {}).get("result") or {}).get("message_id")
            if msg_id:
                registrar_mensagem_telegram(int(msg_id), str(TELEGRAM_CHAT_ID))
        except Exception:
            pass
        return True
    except requests.HTTPError as e:
        status = e.response.status_code if e.response is not None else None
        motivo = e.response.reason if e.response is not None else "sem detalhe"
        logger.error(f"Erro ao enviar mensagem no Telegram: HTTP {status} ({motivo})")
        return False
    except requests.RequestException as e:
        logger.error(
            f"Erro ao enviar mensagem no Telegram: {type(e).__name__} "
            "(falha de conexão, sem resposta do servidor)"
        )
        return False


def _classificar_temperatura(pontos: int) -> tuple[str, str]:
    if pontos >= 85:
        return "🔥", "FERVIDA"
    if pontos >= 68:
        return "☀️", "QUENTE"
    if pontos >= 45:
        return "🌤️", "MORNA"
    return "🧊", "FRIA"


def _linha_relevancia(pontos: int) -> str:
    """Formata a temperatura da oferta (0–100) com badge visual expressivo."""
    emoji, nivel = _classificar_temperatura(pontos)
    return f"{emoji} {nivel} ({pontos}/100)"


def _teclado_feedback(job_id: str) -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "👍", "callback_data": f"fb|1|{job_id}"},
                {"text": "👎", "callback_data": f"fb|0|{job_id}"},
            ],
            [
                {"text": "📩 Candidatei", "callback_data": f"st|cand|{job_id}"},
                {"text": "🤝 Aceita", "callback_data": f"st|aceite|{job_id}"},
            ],
        ]
    }


def _etiqueta_frescor(job) -> str:
    if not getattr(job, "publicado_em", ""):
        return ""
    if getattr(job, "publicacao_antiga", False):
        return f"⚠️ Postada {job.publicado_em}"
    return f"⏰ {job.publicado_em}"


def _etiqueta_modalidade_job(job) -> str:
    mod_norm = _normalizar(getattr(job, "modalidade", "") or "")
    verificada = bool(getattr(job, "modalidade_verificada", False))
    if mod_norm in ("remoto", "remota"):
        base = "100% Remoto (Confirmado)" if verificada else "Remoto (Não verificado)"
        alcance = getattr(job, "rotulo_alcance_remoto", "")
        return f"{base} · {alcance}" if alcance else base
    if mod_norm in ("hibrido", "hibrida"):
        return "Híbrido"
    if mod_norm == "presencial":
        return "Presencial"
    return "Local / Não especificado"


def _gerar_tags(job) -> str:
    """Gera hashtags visuais com borda de palavra para evitar falsos positivos."""
    tags = []
    titulo_norm = _normalizar(job.titulo)
    local_norm = _normalizar(job.local)
    mod_norm = _normalizar(job.modalidade)

    if any(_contem_termo(t, titulo_norm) for t in ("estagio", "estagiario", "intern", "internship", "trainee")):
        tags.append("#Estágio")
    elif any(_contem_termo(t, titulo_norm) for t in ("junior", "jr")):
        tags.append("#Júnior")
    elif any(_contem_termo(t, titulo_norm) for t in ("pleno", "pl", "mid", "mid-level")):
        tags.append("#Pleno")

    # Checa híbrido/presencial ANTES de remoto para evitar #Remoto falso em textos mistos.
    if "hibrid" in mod_norm or "hybrid" in titulo_norm or "hibrid" in local_norm:
        tags.append("#Híbrido")
    elif "presencial" in mod_norm or "on-site" in titulo_norm or "onsite" in titulo_norm or "presencial" in local_norm:
        tags.append("#Presencial")
    elif "remot" in mod_norm or "remot" in local_norm or "remote" in titulo_norm:
        tags.append("#Remoto")
        alcance = getattr(job, "rotulo_alcance_remoto", "")
        if "Brasil" in alcance:
            tags.append("#Brasil")
        elif "LATAM" in alcance:
            tags.append("#LATAM")
        elif "Global" in alcance or "Aberto" in alcance:
            tags.append("#Global")

    if getattr(job, "categoria_oferta", "") == "bico" or getattr(job, "e_prestacao_servico", False):
        contrato_low = (getattr(job, "tipo_contrato", "") or "").lower()
        if "freelance" in contrato_low:
            tags.append("#Freelance")
        elif "pj" in contrato_low or "b2b" in contrato_low:
            tags.append("#PJ")
        else:
            tags.append("#Bico")
    elif (getattr(job, "tipo_contrato", "") or "").lower() == "clt":
        tags.append("#CLT")

    if getattr(job, "eh_startup", False):
        tags.append("#Startup")

    tech_map = [
        ("embedded", "#Embedded"),
        ("embarcado", "#Embarcados"),
        ("embarcados", "#Embarcados"),
        ("firmware", "#Firmware"),
        ("c++", "#CPlusPlus"),
        ("c/c++", "#CPlusPlus"),
        ("rtos", "#RTOS"),
        ("freertos", "#FreeRTOS"),
        ("embedded linux", "#EmbeddedLinux"),
        ("linux embarcado", "#EmbeddedLinux"),
        ("esp32", "#ESP32"),
        ("stm32", "#STM32"),
        ("arm", "#ARM"),
        ("dsp", "#DSP"),
        ("signal processing", "#SignalProcessing"),
        ("processamento de sinais", "#DSP"),
        ("telecom", "#Telecom"),
        ("wireless", "#Wireless"),
        ("5g", "#5G"),
        ("6g", "#6G"),
        ("rf", "#RF"),
        ("sdr", "#SDR"),
        ("ble", "#BLE"),
        ("bluetooth", "#Bluetooth"),
        ("iot", "#IoT"),
        ("computer vision", "#ComputerVision"),
        ("visao computacional", "#ComputerVision"),
        ("edge ai", "#EdgeAI"),
        ("tinyml", "#TinyML"),
        ("pytorch", "#PyTorch"),
        ("tensorflow", "#TensorFlow"),
        ("fpga", "#FPGA"),
        ("vhdl", "#VHDL"),
        ("python", "#Python"),
        ("translator", "#Traducao"),
        ("tradutor", "#Traducao"),
    ]
    for termo, tag in tech_map:
        if _contem_termo(termo, titulo_norm) and tag not in tags:
            tags.append(tag)

    return " ".join(tags)


def _formatar_dias(dias: float) -> str:
    if dias < 1.0:
        horas = max(1, round(dias * 24))
        return f"~{horas}h"
    return f"~{dias:.1f} dia(s)"


def _resumo_espera_oferta(job) -> str:
    """Retorna estimativa baseada no histórico real de aceites para a empresa ou perfil."""
    stats = obter_estatisticas_espera(getattr(job, "empresa", ""))
    if stats["empresa_amostras"] > 0 and stats["empresa_media_dias"] is not None:
        return f"{_formatar_dias(stats['empresa_media_dias'])} nesta empresa (n={stats['empresa_amostras']})"
    if stats["pj_amostras"] > 0 and stats["pj_media_dias"] is not None:
        return f"{_formatar_dias(stats['pj_media_dias'])} em PJ/Startups (n={stats['pj_amostras']})"
    if stats["geral_amostras"] > 0 and stats["geral_media_dias"] is not None:
        return f"{_formatar_dias(stats['geral_media_dias'])} no histórico geral (n={stats['geral_amostras']})"
    return "Sem histórico de aceite ainda (use 📩/🤝 abaixo)"


def formatar_relatorio_espera(stats: dict | None = None) -> str:
    """Formata o resumo de tempo médio de espera até o aceite para o Telegram."""
    dados = stats if stats is not None else obter_estatisticas_espera()
    linhas = ["⏱️ <b>Tempo Médio de Espera p/ Aceite</b>\n"]

    if dados["geral_amostras"] > 0 and dados["geral_media_dias"] is not None:
        linhas.append(
            f"• <b>Geral:</b> {_formatar_dias(dados['geral_media_dias'])} "
            f"({dados['geral_amostras']} posição(ões) aceita(s))"
        )
    else:
        linhas.append("• <b>Geral:</b> Sem posições aceitas registradas ainda.")

    if dados["pj_amostras"] > 0 and dados["pj_media_dias"] is not None:
        linhas.append(
            f"• <b>PJ / Startups:</b> {_formatar_dias(dados['pj_media_dias'])} "
            f"({dados['pj_amostras']} aceite(s))"
        )

    if dados["em_aberto_count"] > 0 and dados["em_aberto_media_dias"] is not None:
        linhas.append(
            f"• <b>Aguardando retorno:</b> {dados['em_aberto_count']} candidatura(s), "
            f"média de {_formatar_dias(dados['em_aberto_media_dias'])} em aberto"
        )

    if dados["por_empresa"]:
        linhas.append("\n<b>Por empresa:</b>")
        for empresa, media, amostras in dados["por_empresa"]:
            linhas.append(
                f"  - {html.escape(str(empresa))}: {_formatar_dias(media)} (n={amostras})"
            )

    linhas.append("\n<i>Use 📩 Candidatei e 🤝 Aceita nos cards (ou /candidatei &lt;link&gt; e /aceite &lt;link&gt;).</i>")
    return "\n".join(linhas)


def _formatar_corpo_oferta(job, exploratoria: bool = False) -> str:
    emoji, nivel = _classificar_temperatura(job.relevancia)
    etiqueta_mod = _etiqueta_modalidade_job(job)
    frescor = _etiqueta_frescor(job)

    cabecalho = f"{emoji} <b>{nivel} ({job.relevancia}/100)</b> · <code>{html.escape(etiqueta_mod)}</code>"
    if frescor:
        cabecalho += f" · <code>{html.escape(frescor)}</code>"
    if exploratoria:
        cabecalho = f"🧭 <b>Exploratória</b> · {cabecalho}"

    linha_empresa_cargo = (
        f"<b>Empresa:</b> {html.escape(str(job.empresa))} | "
        f"<b>Cargo:</b> {html.escape(str(job.titulo))}"
    )

    temp_detalhe = getattr(job, "temperatura_detalhe", None)
    linha_termometro = ""
    if temp_detalhe:
        linha_termometro = f"<b>Termômetro:</b> <code>{html.escape(temp_detalhe.resumo_eixos)}</code>\n"

    tipo_rotulo = "🛠️ Bico" if getattr(job, "categoria_oferta", "") == "bico" else "💼 Posição"
    contrato = getattr(job, "tipo_contrato", "") or "Não especificado"
    salario = getattr(job, "salario", "") or "Não informada"
    linha_comercial = (
        f"<b>Tipo:</b> {tipo_rotulo} ({html.escape(str(contrato))}) · "
        f"💰 <code>{html.escape(str(salario))}</code>"
    )

    linha_meta = (
        f"<b>Site:</b> {html.escape(str(job.site))} · "
        f"<b>Local:</b> {html.escape(str(job.local))} · "
        f"<b>Nível:</b> {html.escape(str(job.senioridade))}"
    )
    if getattr(job, "eh_startup", False):
        linha_meta += " · 🚀 <b>Startup</b>"

    espera = _resumo_espera_oferta(job)
    linha_espera = f"⏱️ <b>Espera p/ aceite:</b> <code>{html.escape(espera)}</code>\n"

    tags = _gerar_tags(job)
    linha_tags = f"🏷️ <i>{html.escape(tags)}</i>\n\n" if tags else "\n"

    return (
        f"{cabecalho}\n"
        f"{linha_empresa_cargo}\n"
        f"{linha_termometro}"
        f"{linha_comercial}\n"
        f"{linha_meta}\n"
        f"{linha_espera}"
        f"{linha_tags}"
        f"<b>Link:</b>\n{html.escape(str(job.link))}"
    )


def notificar_vaga(job) -> bool:
    return enviar_mensagem(_formatar_corpo_oferta(job, exploratoria=False), reply_markup=_teclado_feedback(job.id))


def notificar_vaga_exploratoria(job) -> bool:
    texto = (
        f"{_formatar_corpo_oferta(job, exploratoria=True)}\n\n"
        "<i>Achada em eixo exploratório — confirme a modalidade no link.</i>"
    )
    return enviar_mensagem(texto, reply_markup=_teclado_feedback(job.id))


_LIMITE_CHARS_DIGEST = 3500


def _formatar_linha_digest(item: tuple) -> str:
    # Suporta tupla estendida (11 colunas) de obter_top_vagas_ultimas_24h e tupla legada (5 colunas).
    if len(item) >= 11:
        titulo, empresa, link, relevancia, exploratoria, _, modalidade, mod_verificada, salario, site, _ = item[:11]
    else:
        titulo, empresa, link, relevancia, exploratoria = item[:5]
        modalidade, mod_verificada, salario, site = "", 0, "", ""

    score = int(relevancia or 0)
    emoji, _ = _classificar_temperatura(score)
    prefixo = "🧭 " if exploratoria else ""

    extras = []
    if modalidade:
        if _normalizar(modalidade) == "remoto":
            extras.append("100% Remoto" if mod_verificada else "Remoto*")
        else:
            extras.append(modalidade)
    if salario:
        extras.append(salario)
    if site:
        extras.append(site)
    sufixo = f" <i>({' · '.join(html.escape(str(x)) for x in extras)})</i>" if extras else ""

    return (
        f'{prefixo}{emoji} <b>{score}/100</b> '
        f'<a href="{html.escape(str(link), quote=True)}">{html.escape(str(titulo))}</a> — '
        f'{html.escape(str(empresa))}{sufixo}'
    )


def montar_digest_24h(
    permanentes: list[tuple],
    bicos: list[tuple],
    titulo_periodo: str = "Digest 24h",
    resumo_espera: str = "",
) -> list[str]:
    """Monta mensagens HTML do digest com Top 10 das últimas 24h dividido em
    seções: 💼 Vagas Permanentes e 🛠️ Bicos & Projetos."""
    linhas: list[str] = []
    if permanentes:
        linhas.append("💼 <b>Vagas Permanentes</b>")
        linhas.extend(_formatar_linha_digest(v) for v in permanentes)
    if bicos:
        if linhas:
            linhas.append("")
        linhas.append("🛠️ <b>Bicos & Projetos</b>")
        linhas.extend(_formatar_linha_digest(v) for v in bicos)

    if not linhas:
        return []

    if resumo_espera:
        linhas.append("")
        linhas.append(f"⏱️ <i>{html.escape(str(resumo_espera))}</i>")

    total_itens = len(permanentes) + len(bicos)
    partes: list[list[str]] = []
    parte_atual: list[str] = []
    tamanho_atual = 0

    for linha in linhas:
        if parte_atual and tamanho_atual + len(linha) + 1 > _LIMITE_CHARS_DIGEST:
            partes.append(parte_atual)
            parte_atual, tamanho_atual = [], 0
        parte_atual.append(linha)
        tamanho_atual += len(linha) + 1
    if parte_atual:
        partes.append(parte_atual)

    total_partes = len(partes)
    mensagens = []
    for i, parte in enumerate(partes, start=1):
        cabecalho = f"📋 <b>{html.escape(titulo_periodo)}</b> (Top {total_itens} últimas 24h)"
        if total_partes > 1:
            cabecalho += f" — parte {i}/{total_partes}"
        mensagens.append(cabecalho + "\n\n" + "\n".join(parte))
    return mensagens


def enviar_digest_24h(
    permanentes: list[tuple],
    bicos: list[tuple],
    titulo_periodo: str = "Digest 24h",
    resumo_espera: str = "",
) -> bool:
    if not permanentes and not bicos:
        return True
    return all(
        enviar_mensagem(msg)
        for msg in montar_digest_24h(permanentes, bicos, titulo_periodo, resumo_espera=resumo_espera)
    )


def montar_digest(vagas: list[tuple], rotulo_perfil: str) -> list[str]:
    """Compatibilidade com assinatura legada."""
    vagas_top = vagas[:20]
    linhas = [_formatar_linha_digest(v) for v in vagas_top]
    partes: list[list[str]] = []
    parte_atual: list[str] = []
    tamanho_atual = 0
    for linha in linhas:
        if parte_atual and tamanho_atual + len(linha) + 1 > _LIMITE_CHARS_DIGEST:
            partes.append(parte_atual)
            parte_atual, tamanho_atual = [], 0
        parte_atual.append(linha)
        tamanho_atual += len(linha) + 1
    if parte_atual:
        partes.append(parte_atual)

    total_partes = len(partes)
    mensagens = []
    for i, parte in enumerate(partes, start=1):
        cabecalho = f"📋 <b>Digest diário — {html.escape(rotulo_perfil)}</b> ({len(vagas)} vaga(s))"
        if total_partes > 1:
            cabecalho += f" — parte {i}/{total_partes}"
        mensagens.append(cabecalho + "\n\n" + "\n".join(parte))
    return mensagens


def enviar_digest(vagas: list[tuple], rotulo_perfil: str) -> bool:
    if not vagas:
        return True
    return all(enviar_mensagem(mensagem) for mensagem in montar_digest(vagas, rotulo_perfil))


def _chamar_api_telegram(metodo: str, payload: dict) -> dict | None:
    if not TELEGRAM_BOT_TOKEN:
        return None

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{metodo}"
    try:
        resposta = requests.post(url, data=payload, timeout=10)
        resposta.raise_for_status()
        return resposta.json()
    except requests.HTTPError as e:
        status = e.response.status_code if e.response is not None else None
        motivo = e.response.reason if e.response is not None else "sem detalhe"
        logger.error(f"Erro ao chamar Telegram {metodo}: HTTP {status} ({motivo})")
        return None
    except requests.RequestException as e:
        logger.error(
            f"Erro ao chamar Telegram {metodo}: {type(e).__name__} "
            "(falha de conexão, sem resposta do servidor)"
        )
        return None


def limpar_chat_telegram(chat_id: str | None = None) -> dict[str, int]:
    """Apaga as mensagens enviadas pelo bot e registradas no banco.

    Observação da Bot API: em chats privados, o Telegram só permite deletar
    mensagens com menos de 48h (em supergrupos com admin não há esse limite).
    Mensagens já apagadas ou expiradas (>48h) são removidas do registro local.
    """
    alvo_chat = str(chat_id or TELEGRAM_CHAT_ID or "")
    if not TELEGRAM_BOT_TOKEN or not alvo_chat:
        return {"total": 0, "deletadas": 0, "expiradas": 0, "erros": 0}

    registros = obter_mensagens_telegram(alvo_chat)
    if not registros:
        return {"total": 0, "deletadas": 0, "expiradas": 0, "erros": 0}

    ids = [r[0] for r in registros]
    deletadas = 0
    expiradas = 0
    erros = 0
    remover_ids: list[int] = []

    for i in range(0, len(ids), 100):
        lote = ids[i:i + 100]
        res = _chamar_api_telegram("deleteMessages", {
            "chat_id": alvo_chat,
            "message_ids": json.dumps(lote),
        })
        if res and res.get("ok"):
            deletadas += len(lote)
            remover_ids.extend(lote)
            continue

        # Fallback individual para não perder o lote inteiro se 1 mensagem expirou (>48h)
        for mid in lote:
            res_ind = _chamar_api_telegram("deleteMessage", {
                "chat_id": alvo_chat,
                "message_id": mid,
            })
            if res_ind and res_ind.get("ok"):
                deletadas += 1
                remover_ids.append(mid)
            else:
                expiradas += 1
                remover_ids.append(mid)

    remover_mensagens_telegram(remover_ids)
    logger.info(
        f"[Telegram] Limpeza concluída: {deletadas} apagada(s), "
        f"{expiradas} expirada(s)/inalcançável(is) (>48h chat privado), {erros} erro(s)."
    )
    return {"total": len(ids), "deletadas": deletadas, "expiradas": expiradas, "erros": erros}


def _parsear_callback_data(data: str) -> tuple[str, str] | None:
    partes = (data or "").split("|")
    if len(partes) != 3 or partes[0] != "fb" or partes[1] not in ("1", "0"):
        return None
    return partes[2], ("positivo" if partes[1] == "1" else "negativo")


def _parsear_callback_funil(data: str) -> tuple[str, str] | None:
    partes = (data or "").split("|")
    if len(partes) != 3 or partes[0] != "st" or partes[1] not in ("cand", "aceite"):
        return None
    return partes[2], partes[1]


_OFFSET_CHAVE = "telegram_update_offset"


def _preservar_linha_teclado(mensagem: dict, indice: int, fallback: list[dict]) -> list[dict]:
    linhas = (mensagem.get("reply_markup") or {}).get("inline_keyboard") or []
    if len(linhas) > indice and isinstance(linhas[indice], list) and linhas[indice]:
        return linhas[indice]
    return fallback


def processar_feedback_pendente():
    """Consome cliques em 👍/👎, funil (📩 Candidatei / 🤝 Aceita) e comandos
    (/limpar, /espera, /tempo, /candidatei, /aceite) enviados ao bot."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return

    payload = {
        "timeout": 0,
        "limit": 100,
        "allowed_updates": json.dumps(["callback_query", "message"]),
    }
    offset_salvo = obter_metadado(_OFFSET_CHAVE)
    if offset_salvo:
        payload["offset"] = str(int(offset_salvo) + 1)

    resultado = _chamar_api_telegram("getUpdates", payload)
    if resultado is None or not resultado.get("ok"):
        return

    updates = resultado.get("result", [])
    if not updates:
        return

    maior_update_id = None
    pediu_limpeza = False
    pediu_espera = False
    acoes_texto: list[tuple[str, str]] = []

    for update in updates:
        update_id = update.get("update_id")
        if update_id is not None:
            maior_update_id = update_id if maior_update_id is None else max(maior_update_id, update_id)

        msg = update.get("message")
        if msg:
            chat_msg = str((msg.get("chat") or {}).get("id", ""))
            texto_bruto = (msg.get("text") or "").strip()
            texto_msg = texto_bruto.lower()
            if chat_msg == str(TELEGRAM_CHAT_ID):
                if re.match(r"^/limpar(?:\s|$)", texto_msg):
                    pediu_limpeza = True
                elif re.match(r"^/(?:espera|tempo)(?:\s|$)", texto_msg):
                    pediu_espera = True
                elif m_cand := re.match(r"^/candidatei\s+(\S+)", texto_bruto, re.IGNORECASE):
                    acoes_texto.append(("cand", m_cand.group(1)))
                elif m_aceite := re.match(r"^/aceite\s+(\S+)", texto_bruto, re.IGNORECASE):
                    acoes_texto.append(("aceite", m_aceite.group(1)))

        callback = update.get("callback_query")
        if not callback:
            continue

        mensagem = callback.get("message") or {}
        chat_id = str((mensagem.get("chat") or {}).get("id", ""))
        if not chat_id or chat_id != str(TELEGRAM_CHAT_ID):
            continue

        raw_data = callback.get("data", "")
        parseado_fb = _parsear_callback_data(raw_data)
        parseado_funil = _parsear_callback_funil(raw_data) if parseado_fb is None else None

        if parseado_fb is not None:
            job_id, feedback = parseado_fb
            definir_feedback(job_id, feedback)
            emoji = "👍" if feedback == "positivo" else "👎"
            texto_toast = f"Registrado: {emoji}"
            linha_fb = [{"text": f"✅ Registrado: {emoji}", "callback_data": "fb|ok|-"}]
            linha_funil = _preservar_linha_teclado(
                mensagem, 1, _teclado_feedback(job_id)["inline_keyboard"][1]
            )
            novo_teclado = {"inline_keyboard": [linha_fb, linha_funil]}
        elif parseado_funil is not None:
            job_id, acao = parseado_funil
            linha_fb = _preservar_linha_teclado(
                mensagem, 0, _teclado_feedback(job_id)["inline_keyboard"][0]
            )
            if acao == "cand":
                registrar_candidatura(job_id)
                texto_toast = "📩 Candidatura registrada!"
                linha_funil = [
                    {"text": "✅ Candidatei", "callback_data": "st|ok|-"},
                    {"text": "🤝 Aceita", "callback_data": f"st|aceite|{job_id}"},
                ]
            else:
                dias = registrar_aceite(job_id)
                texto_toast = (
                    f"🤝 Aceite! Espera: {_formatar_dias(dias)}"
                    if dias is not None
                    else "🤝 Aceite registrado!"
                )
                linha_funil = [{"text": "🤝 Aceite registrado", "callback_data": "st|ok|-"}]
            novo_teclado = {"inline_keyboard": [linha_fb, linha_funil]}
        else:
            texto_toast = "Já registrado."
            novo_teclado = None

        _chamar_api_telegram("answerCallbackQuery", {
            "callback_query_id": callback["id"],
            "text": texto_toast,
        })

        if novo_teclado is not None and mensagem.get("message_id"):
            _chamar_api_telegram("editMessageReplyMarkup", {
                "chat_id": chat_id,
                "message_id": mensagem["message_id"],
                "reply_markup": json.dumps(novo_teclado),
            })

    if maior_update_id is not None:
        definir_metadado(_OFFSET_CHAVE, str(maior_update_id))

    for acao, alvo in acoes_texto:
        if acao == "cand":
            ok = registrar_candidatura(alvo)
            enviar_mensagem(
                "📩 <b>Candidatura registrada</b> — contagem de espera iniciada."
                if ok
                else f"⚠️ Vaga não encontrada no banco: <code>{html.escape(alvo)}</code>"
            )
        else:
            dias = registrar_aceite(alvo)
            enviar_mensagem(
                f"🤝 <b>Aceite registrado!</b> Tempo de espera medido: <b>{html.escape(_formatar_dias(dias))}</b>"
                if dias is not None
                else f"⚠️ Vaga não encontrada no banco: <code>{html.escape(alvo)}</code>"
            )

    if pediu_espera:
        enviar_mensagem(formatar_relatorio_espera())

    if pediu_limpeza:
        res = limpar_chat_telegram(str(TELEGRAM_CHAT_ID))
        enviar_mensagem(
            f"🧹 <b>Limpeza do chat executada</b>\n\n"
            f"• Mensagens apagadas: <b>{res['deletadas']}</b>\n"
            f"• Expiradas (&gt;48h em chat privado): <b>{res['expiradas']}</b>"
        )

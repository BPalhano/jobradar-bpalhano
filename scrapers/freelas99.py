import html as html_lib
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote_plus

import requests

from core.job import Job, extrair_salario
from core.logger import get_logger
from scrapers.base import BaseScraper

logger = get_logger()

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
}

_RE_ITEM = re.compile(r'<li class="[^"]*result-item[^"]*"[^>]*>(.*?)</li>', re.S)
_RE_LINK = re.compile(r'<h1 class="title">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_RE_TS = re.compile(r'cp-datetime="(\d+)"')
_RE_DESC = re.compile(r'data-content="([^"]*)"')


def _limpar_termo(termo: str) -> str:
    return re.sub(r"\s+(?:remote|remoto|t[eé]l[eé]travail)\b", "", termo, flags=re.IGNORECASE).strip()


def _formatar_timestamp_ms(ms_str: str) -> str:
    try:
        dt = datetime.fromtimestamp(int(ms_str) / 1000, tz=timezone.utc)
        dias = (datetime.now(timezone.utc) - dt).days
        if dias <= 0:
            return "hoje"
        if dias == 1:
            return "ontem"
        return f"há {dias} dias"
    except (ValueError, OSError):
        return ""


class Freelas99Scraper(BaseScraper):
    """Scraper leve (HTTP puro, sem Playwright) para projetos no 99Freelas."""

    def __init__(self, termos_busca: list[str]):
        vistos: set[str] = set()
        limpos: list[str] = []
        for t in termos_busca:
            tl = _limpar_termo(t)
            if tl and tl.lower() not in vistos:
                vistos.add(tl.lower())
                limpos.append(tl)
        self.termos_busca = limpos

    def buscar_vagas(self) -> list[Job]:
        vagas: list[Job] = []
        falhas_consecutivas = 0

        for termo in self.termos_busca:
            if falhas_consecutivas >= 3:
                logger.warning("[99Freelas] Circuit breaker acionado após 3 falhas seguidas.")
                break
            url = f"https://www.99freelas.com.br/projects?q={quote_plus(termo)}"
            try:
                resp = requests.get(url, headers=_HEADERS, timeout=15)
                if resp.status_code != 200:
                    logger.warning(f"[99Freelas] HTTP {resp.status_code} para '{termo}'.")
                    falhas_consecutivas += 1
                    continue
                falhas_consecutivas = 0
                vagas.extend(self._parsear_html(resp.text))
                time.sleep(0.5)
            except requests.RequestException as e:
                logger.warning(f"[99Freelas] Erro ao buscar '{termo}': {type(e).__name__}")
                falhas_consecutivas += 1

        logger.info(f"[99Freelas] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas

    def _parsear_html(self, corpo: str) -> list[Job]:
        vagas: list[Job] = []
        for bloco in _RE_ITEM.findall(corpo):
            m_link = _RE_LINK.search(bloco)
            if not m_link:
                continue
            href, titulo_raw = m_link.group(1), m_link.group(2)
            titulo = html_lib.unescape(re.sub(r"<[^>]+>", "", titulo_raw)).strip()
            if not titulo or href.startswith("/project/new"):
                continue

            link = f"https://www.99freelas.com.br{href.split('?')[0]}" if href.startswith("/") else href.split("?")[0]
            m_ts = _RE_TS.search(bloco)
            publicado_em = _formatar_timestamp_ms(m_ts.group(1)) if m_ts else ""

            m_desc = _RE_DESC.search(bloco)
            desc = html_lib.unescape(re.sub(r"<[^>]+>", " ", m_desc.group(1))) if m_desc else ""
            salario = extrair_salario(desc)

            vagas.append(Job(
                titulo=titulo,
                empresa="Cliente 99Freelas",
                local="Remoto (Brasil)",
                link=link,
                site="99Freelas",
                publicado_em=publicado_em,
                modalidade="Remoto",
                salario=salario,
                tipo_contrato="Prestação de Serviços / Freelance",
                escopo_indefinido=True,
                modalidade_verificada=True,
                categoria_oferta="bico",
            ))
        return vagas

import html as html_lib
import re
import time

import requests

from core.job import Job, _e_remoto, _modalidade_pelo_texto, _normalizar, extrair_salario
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

_RE_CARD = re.compile(r'<div class="cell-list[^"]*">(.*?)</a>', re.S)
_RE_HREF = re.compile(r'href="(/jobs/[^"]+)"')
_RE_TITULO = re.compile(r"<h3[^>]*>(.*?)</h3>", re.S)
_RE_ICONES = re.compile(
    r"<span[^>]*>\s*<i[^>]*class=[\"']([^\"']+)[\"'][^>]*></i>\s*([^<]+)\s*</span>",
    re.S,
)

MAX_PAGINAS = 2

_ROTAS_PJ_STARTUPS = (
    ("https://programathor.com.br/jobs", {"contract_type": "PJ", "company_type": "Startup"}),
    ("https://programathor.com.br/jobs", {"contract_type": "PJ", "expertise": "Pleno"}),
)


def _limpar_texto(texto: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", texto or ""))).strip()


class ProgramathorScraper(BaseScraper):
    """Scraper HTTP leve para vagas PJ e de startups no Programathor."""

    def __init__(self, termos_busca: list[str] | None = None):
        self.termos_busca = termos_busca or []

    def buscar_vagas(self) -> list[Job]:
        vagas: list[Job] = []
        links_vistos: set[str] = set()

        for url_base, params_base in _ROTAS_PJ_STARTUPS:
            for pagina in range(1, MAX_PAGINAS + 1):
                params = dict(params_base)
                if pagina > 1:
                    params["page"] = str(pagina)
                try:
                    resp = requests.get(url_base, params=params, headers=_HEADERS, timeout=15)
                    if resp.status_code != 200:
                        logger.warning(f"[Programathor] HTTP {resp.status_code} na página {pagina}.")
                        break
                    lote = self._parsear_html(resp.text)
                    if not lote:
                        break
                    for vaga in lote:
                        if vaga.link not in links_vistos:
                            links_vistos.add(vaga.link)
                            vagas.append(vaga)
                    time.sleep(0.5)
                except requests.RequestException as e:
                    logger.warning(f"[Programathor] Falha na requisição: {type(e).__name__}")
                    break

        logger.info(f"[Programathor] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas

    def _parsear_html(self, corpo: str) -> list[Job]:
        vagas: list[Job] = []
        for bloco in _RE_CARD.findall(corpo):
            m_href = _RE_HREF.search(bloco)
            m_titulo = _RE_TITULO.search(bloco)
            if not m_href or not m_titulo:
                continue

            href = m_href.group(1).strip()
            titulo = _limpar_texto(m_titulo.group(1))
            if not titulo:
                continue

            link = f"https://programathor.com.br{href}" if href.startswith("/") else href
            empresa = "Não informado"
            local = "Não informado"
            porte_empresa = ""
            senioridade_declarada = ""
            tipo_contrato = ""
            salario = ""

            for cls_icone, valor_raw in _RE_ICONES.findall(bloco):
                valor = _limpar_texto(valor_raw)
                if not valor:
                    continue
                if "fa-briefcase" in cls_icone:
                    empresa = valor
                elif "map-marker" in cls_icone:
                    local = valor
                elif "fa-building" in cls_icone:
                    porte_empresa = valor
                elif "fa-chart-bar" in cls_icone:
                    senioridade_declarada = valor
                elif "fa-file-alt" in cls_icone:
                    tipo_contrato = "PJ / B2B" if "pj" in _normalizar(valor) else valor
                elif "money" in cls_icone or "R$" in valor:
                    salario = extrair_salario(valor) or valor

            local_norm = _normalizar(local)
            modalidade = ""
            modalidade_verificada = False
            if _e_remoto(local_norm):
                modalidade = "Remoto"
                modalidade_verificada = True
                if local_norm == "remoto":
                    local = "Remoto (Brasil)"
            else:
                modalidade = _modalidade_pelo_texto(f"{titulo} {local}") or ""

            vagas.append(Job(
                titulo=titulo,
                empresa=empresa,
                local=local,
                link=link,
                site="Programathor",
                modalidade=modalidade,
                salario=salario,
                tipo_contrato=tipo_contrato,
                modalidade_verificada=modalidade_verificada,
                porte_empresa=porte_empresa,
                senioridade_declarada=senioridade_declarada,
            ))
        return vagas

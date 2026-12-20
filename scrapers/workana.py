
import re
import time
from urllib.parse import quote_plus
from playwright.sync_api import sync_playwright

from core.job import Job, extrair_data_publicacao
from core.logger import get_logger
from scrapers.base import BaseScraper

logger = get_logger()


def _limpar_termo_bico(termo: str) -> str:
    return re.sub(r"\s+(?:remote|remoto|t[eé]l[eé]travail)\b", "", termo, flags=re.IGNORECASE).strip()


class WorkanaScraper(BaseScraper):
    """Scraper para Workana (workana.com) — plataforma de projetos,
    freelance, prestação de serviços e trabalho remoto.
    """

    def __init__(self, termos_busca: list[str]):
        # Limpa termos que carregam sufixo "remote" e remove duplicatas preservando ordem
        vistos: set[str] = set()
        limpos: list[str] = []
        for t in termos_busca:
            tl = _limpar_termo_bico(t)
            if tl and tl.lower() not in vistos:
                vistos.add(tl.lower())
                limpos.append(tl)
        self.termos_busca = limpos

    def buscar_vagas(self) -> list[Job]:
        vagas: list[Job] = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled"],
                )
                context = browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                    ),
                    viewport={"width": 1280, "height": 800},
                    locale="pt-BR",
                )
                page = context.new_page()
                try:
                    for termo in self.termos_busca:
                        vagas.extend(self._buscar_termo(page, termo))
                finally:
                    browser.close()
        except Exception as e:
            logger.error(f"[Workana] Erro ao iniciar navegador: {e}")

        logger.info(f"[Workana] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas

    def _buscar_termo(self, page, termo: str) -> list[Job]:
        logger.info(f"[Workana] Buscando projetos: {termo}")
        vagas: list[Job] = []
        termo_url = quote_plus(termo)
        url = f"https://www.workana.com/jobs?query={termo_url}"

        try:
            page.goto(url, wait_until="networkidle", timeout=30000)
            time.sleep(1.5)

            items = page.locator(".project-item").all()
            for item in items:
                try:
                    link_el = item.locator('a[href*="/job/"]').first
                    if not link_el.count():
                        continue

                    titulo = link_el.inner_text().strip()
                    href = link_el.get_attribute("href") or ""
                    if not href:
                        continue

                    link = f"https://www.workana.com{href}" if href.startswith("/") else href

                    if (titulo.endswith("...") or titulo.endswith("…")) and "/job/" in href:
                        slug = href.split("/job/")[-1].split("?")[0].replace("-", " ").strip()
                        if slug:
                            titulo = slug.capitalize()

                    budget_el = item.locator(".budget, .values").first
                    salario = budget_el.inner_text().strip() if budget_el.count() else ""

                    date_el = item.locator(".date, time").first
                    data_publicacao = date_el.inner_text().strip() if date_el.count() else ""
                    if not data_publicacao:
                        data_publicacao = extrair_data_publicacao(item.inner_text())

                    country_el = item.locator('a[href*="country="]').first
                    pais_cliente = country_el.inner_text().strip() if country_el.count() else ""
                    local = f"Remoto ({pais_cliente})" if pais_cliente else "Remoto (Mundial)"

                    vagas.append(Job(
                        titulo=titulo,
                        empresa="Cliente Workana",
                        local=local,
                        link=link,
                        site="Workana",
                        publicado_em=data_publicacao,
                        modalidade="Remoto",
                        salario=salario,
                        tipo_contrato="Prestação de Serviços / Freelance",
                        escopo_indefinido=True,
                        modalidade_verificada=True,
                        categoria_oferta="bico",
                    ))
                except Exception as e:
                    logger.warning(f"[Workana] Erro ao processar projeto: {e}")
                    continue
        except Exception as e:
            logger.error(f"[Workana] Erro ao buscar '{termo}': {e}")

        return vagas

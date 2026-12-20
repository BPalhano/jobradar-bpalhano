
import time
from urllib.parse import quote_plus

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

from core.job import Job, extrair_data_publicacao
from core.logger import get_logger
from scrapers.base import BaseScraper

logger = get_logger()

_MODALIDADES = {"remoto", "híbrido", "hibrido", "presencial"}

MAX_PAGINAS = 3


class GupyScraper(BaseScraper):
    """Busca vagas no portal público da Gupy (https://portal.gupy.io)."""

    def __init__(self, termos_busca: list[str]):
        self.termos_busca = termos_busca

    def buscar_vagas(self) -> list[Job]:
        vagas: list[Job] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            try:
                for termo in self.termos_busca:
                    vagas.extend(self._buscar_termo(page, termo))
            finally:
                browser.close()

        logger.info(f"[Gupy] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas

    def _buscar_termo(self, page, termo: str) -> list[Job]:
        logger.info(f"[Gupy] Buscando: {termo}")
        vagas: list[Job] = []
        base_url = f"https://portal.gupy.io/job-search/term={quote_plus(termo)}"

        try:
            for pagina in range(1, MAX_PAGINAS + 1):
                url = base_url if pagina == 1 else f"{base_url}?page={pagina}"
                page.goto(url, timeout=60000)
                sem_resultados = False
                try:
                    page.wait_for_selector("a:has(h3)", timeout=12000)
                except PlaywrightTimeoutError:
                    if "Nenhum resultado foi encontrado" in page.inner_text("body"):
                        if pagina == 1:
                            logger.info(f"[Gupy] 0 resultados reais para '{termo}'.")
                        sem_resultados = True
                    elif pagina > 1:
                        logger.warning(
                            f"[Gupy] Timeout esperando resultados na página {pagina} de '{termo}'."
                        )
                        break
                    else:
                        raise
                time.sleep(1.5 if not sem_resultados else 0)

                cards = [] if sem_resultados else page.query_selector_all("a:has(h3)")
                if not cards:
                    break

                for card in cards:
                    try:
                        titulo_el = card.query_selector("h3")
                        if not titulo_el:
                            continue
                        titulo = titulo_el.inner_text().strip()

                        empresa_el = card.query_selector("p")
                        empresa = empresa_el.inner_text().strip() if empresa_el else "Não informado"

                        local_el = card.query_selector('[data-testid="job-location"]')
                        cidade = local_el.inner_text().strip() if local_el else "Não informado"

                        modelo = ""
                        for span in card.query_selector_all("span"):
                            texto_span = span.inner_text().strip()
                            if texto_span.lower() in _MODALIDADES:
                                modelo = texto_span
                                break

                        link = card.get_attribute("href")
                        if not link:
                            continue

                        publicado_em = extrair_data_publicacao(card.inner_text())

                        vagas.append(Job(
                            titulo=titulo,
                            empresa=empresa,
                            local=cidade,
                            link=link,
                            site="Gupy",
                            publicado_em=publicado_em,
                            modalidade=modelo,
                        ))
                    except Exception as e:
                        logger.warning(f"[Gupy] Erro ao processar card: {e}")
                        continue

                if sem_resultados:
                    break

        except Exception as e:
            logger.error(f"[Gupy] Erro ao buscar '{termo}': {e}")

        return vagas

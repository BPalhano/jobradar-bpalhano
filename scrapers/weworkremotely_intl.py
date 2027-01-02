
import re
import time
from urllib.parse import quote_plus

from playwright.sync_api import sync_playwright

from core.job import Job, detectar_restricao_pais_exclusiva, extrair_data_publicacao
from core.logger import get_logger
from scrapers.base import BaseScraper

logger = get_logger()


def _limpar_termo_wwr(termo: str) -> str:
    return re.sub(r"\s+(?:remote|remoto|t[eé]l[eé]travail)\b", "", termo, flags=re.IGNORECASE).strip()


class WeWorkRemotelyIntlScraper(BaseScraper):
    """Agregador de vaga 100% remota internacional (weworkremotely.com)."""

    def __init__(self, termos_busca: list[str]):
        vistos: set[str] = set()
        limpos: list[str] = []
        for t in termos_busca:
            tl = _limpar_termo_wwr(t)
            if tl and tl.lower() not in vistos:
                vistos.add(tl.lower())
                limpos.append(tl)
        self.termos_busca = limpos

    def buscar_vagas(self) -> list[Job]:
        vagas: list[Job] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                )
            )
            page.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', { get: () => undefined })"
            )
            try:
                for termo in self.termos_busca:
                    vagas.extend(self._buscar_termo(page, termo))
            finally:
                browser.close()

        logger.info(f"[WeWorkRemotely Intl] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas

    def _buscar_termo(self, page, termo: str) -> list[Job]:
        logger.info(f"[WeWorkRemotely Intl] Buscando: {termo}")
        vagas: list[Job] = []
        termo_url = quote_plus(termo)
        url = f"https://weworkremotely.com/remote-jobs/search?term={termo_url}"

        try:
            page.goto(url, timeout=60000)
            try:
                page.wait_for_selector(
                    "li.new-listing-container, div.advanced_no_results",
                    state="attached",
                    timeout=15000,
                )
            except Exception:
                logger.warning(
                    f"[WeWorkRemotely Intl] Timeout em '{termo}' — possível bloqueio/anti-bot."
                )
                return vagas
            time.sleep(1.5)

            cards = page.query_selector_all("li.new-listing-container")
            if not cards:
                logger.info(f"[WeWorkRemotely Intl] 0 resultados confirmados para '{termo}'.")
                return vagas

            for card in cards:
                try:
                    titulo_el = card.query_selector(".new-listing__header__title")
                    if not titulo_el:
                        continue
                    titulo = titulo_el.inner_text().strip()

                    empresa_el = card.query_selector(".new-listing__company-name")
                    empresa = empresa_el.inner_text().strip() if empresa_el else "Não informado"

                    sede_el = card.query_selector(".new-listing__company-headquarters")
                    sede = sede_el.inner_text().strip() if sede_el else "Não informado"

                    link_el = card.query_selector('a[href^="/remote-jobs/"]')
                    link = link_el.get_attribute("href") if link_el else None
                    if not link:
                        continue
                    link = f"https://weworkremotely.com{link.split('?')[0]}"

                    card_texto = card.inner_text()
                    publicado_em = extrair_data_publicacao(card_texto)
                    restricao = detectar_restricao_pais_exclusiva(card_texto)

                    vagas.append(Job(
                        titulo=titulo,
                        empresa=empresa,
                        local=sede,
                        link=link,
                        site="We Work Remotely",
                        publicado_em=publicado_em,
                        modalidade="Remoto",
                        escopo_indefinido=True,
                        modalidade_verificada=True,
                        restricao_geografica=restricao,
                    ))
                except Exception as e:
                    logger.warning(f"[WeWorkRemotely Intl] Erro ao processar card: {e}")
                    continue

        except Exception as e:
            logger.error(f"[WeWorkRemotely Intl] Erro ao buscar '{termo}': {e}")

        return vagas

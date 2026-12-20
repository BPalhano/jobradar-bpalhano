
import time
from urllib.parse import quote_plus

from playwright.sync_api import sync_playwright

from core.job import Job, _e_remoto, _modalidade_pelo_texto, _normalizar, extrair_data_publicacao
from core.logger import get_logger
from scrapers.base import BaseScraper
from scrapers.linkedin import _USER_AGENT

logger = get_logger()

MAX_PAGINAS = 1


class LinkedInIntlScraper(BaseScraper):
    """Busca vaga remota internacional (fora do Brasil) usando o endpoint guest
    do LinkedIn. Quando `incluir_nao_remoto=False`, executa apenas a passada
    com filtro remoto nativo (`f_WT=2`), evitando metade das requisições."""

    def __init__(
        self,
        termos_busca: list[str],
        locations: list[str],
        incluir_nao_remoto: bool = False,
    ):
        self.termos_busca = termos_busca
        self.locations = locations
        self.incluir_nao_remoto = incluir_nao_remoto

    def buscar_vagas(self) -> list[Job]:
        vagas: list[Job] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(user_agent=_USER_AGENT)
            try:
                for termo in self.termos_busca:
                    for location in self.locations:
                        if self.incluir_nao_remoto:
                            vagas.extend(self._buscar_termo(page, termo, location, remoto=False))
                        vagas.extend(self._buscar_termo(page, termo, location, remoto=True))
            finally:
                browser.close()

        logger.info(f"[LinkedIn Intl] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas

    def _buscar_termo(self, page, termo: str, location: str, remoto: bool) -> list[Job]:
        tag = f"{location}, remoto (f_WT=2)" if remoto else f"{location}, nacional"
        logger.info(f"[LinkedIn Intl] Buscando ({tag}): {termo}")
        vagas: list[Job] = []
        termo_url = quote_plus(termo)
        location_url = quote_plus(location)

        try:
            for pagina in range(MAX_PAGINAS):
                start = pagina * 10
                filtro_wt = "&f_WT=2" if remoto else ""
                url = (
                    "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
                    f"?keywords={termo_url}&location={location_url}{filtro_wt}&start={start}"
                )
                page.goto(url, timeout=60000)
                time.sleep(2)

                cards = page.query_selector_all("li")
                if not cards:
                    if pagina == 0:
                        logger.warning(
                            f"[LinkedIn Intl] Nenhum resultado ({tag}) pra '{termo}' — "
                            "provável bloqueio/rate-limit ou 0 vaga real."
                        )
                    break

                for card in cards:
                    try:
                        titulo_el = card.query_selector("h3.base-search-card__title")
                        if not titulo_el:
                            continue
                        titulo = titulo_el.inner_text().strip()

                        empresa_el = card.query_selector("h4.base-search-card__subtitle a")
                        empresa = empresa_el.inner_text().strip() if empresa_el else "Não informado"

                        local_el = card.query_selector(".job-search-card__location")
                        local = local_el.inner_text().strip() if local_el else "Não informado"
                        card_texto = card.inner_text()

                        if remoto:
                            modalidade = "Remoto"
                        elif _e_remoto(_normalizar(local)):
                            modalidade = "Remoto"
                        else:
                            modalidade = _modalidade_pelo_texto(f"{titulo} {local} {card_texto}") or ""

                        link_el = card.query_selector("a.base-card__full-link")
                        link = link_el.get_attribute("href") if link_el else None
                        if not link:
                            continue
                        link = link.split("?")[0]

                        publicado_em = extrair_data_publicacao(card_texto)

                        vagas.append(Job(
                            titulo=titulo,
                            empresa=empresa,
                            local=local,
                            link=link,
                            site="LinkedIn Internacional",
                            publicado_em=publicado_em,
                            modalidade=modalidade,
                        ))
                    except Exception as e:
                        logger.warning(f"[LinkedIn Intl] Erro ao processar card: {e}")
                        continue

        except Exception as e:
            logger.error(f"[LinkedIn Intl] Erro ao buscar '{termo}' em {location}: {e}")

        return vagas

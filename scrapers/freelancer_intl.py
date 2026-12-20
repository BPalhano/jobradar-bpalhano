import re
import time
from datetime import datetime, timezone

import requests

from core.job import Job
from core.logger import get_logger
from scrapers.base import BaseScraper

logger = get_logger()

_API_URL = "https://www.freelancer.com/api/projects/0.1/projects/active/"
_HEADERS = {"User-Agent": "JobRadar/2.0 (remote-freelance-monitor)"}


def _limpar_termo(termo: str) -> str:
    return re.sub(r"\s+(?:remote|remoto|t[eé]l[eé]travail)\b", "", termo, flags=re.IGNORECASE).strip()


def _formatar_budget(proj: dict) -> str:
    budget = proj.get("budget") or {}
    currency = (proj.get("currency") or {}).get("code", "USD")
    minimo = budget.get("minimum")
    maximo = budget.get("maximum")
    sufixo = "/h" if proj.get("type") == "hourly" else ""
    if minimo is not None and maximo is not None:
        return f"{currency} {int(minimo)} - {int(maximo)}{sufixo}"
    if minimo is not None:
        return f"{currency} {int(minimo)}+{sufixo}"
    return ""


def _formatar_data(ts: int | float | None) -> str:
    if not ts:
        return ""
    try:
        dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
        dias = (datetime.now(timezone.utc) - dt).days
        if dias <= 0:
            return "hoje"
        if dias == 1:
            return "ontem"
        return f"há {dias} dias"
    except (ValueError, OSError):
        return ""


class FreelancerIntlScraper(BaseScraper):
    """Consulta projetos ativos na API pública oficial do Freelancer.com."""

    def __init__(self, termos_busca: list[str], limite_por_termo: int = 20):
        vistos: set[str] = set()
        limpos: list[str] = []
        for t in termos_busca:
            tl = _limpar_termo(t)
            if tl and tl.lower() not in vistos:
                vistos.add(tl.lower())
                limpos.append(tl)
        self.termos_busca = limpos
        self.limite_por_termo = limite_por_termo

    def buscar_vagas(self) -> list[Job]:
        vagas: list[Job] = []
        ids_vistos: set[int] = set()
        falhas = 0

        for termo in self.termos_busca:
            if falhas >= 3:
                logger.warning("[Freelancer.com] Circuit breaker acionado após 3 falhas seguidas.")
                break
            try:
                resp = requests.get(
                    _API_URL,
                    params={"query": termo, "limit": self.limite_por_termo, "compact": "true"},
                    headers=_HEADERS,
                    timeout=15,
                )
                if resp.status_code != 200:
                    logger.warning(f"[Freelancer.com] HTTP {resp.status_code} para '{termo}'.")
                    falhas += 1
                    continue
                falhas = 0
                projetos = ((resp.json() or {}).get("result") or {}).get("projects") or []
                for proj in projetos:
                    pid = proj.get("id")
                    if not pid or pid in ids_vistos:
                        continue
                    ids_vistos.add(pid)
                    titulo = (proj.get("title") or "").strip()
                    seo_url = (proj.get("seo_url") or "").strip()
                    if not titulo or not seo_url:
                        continue

                    link = f"https://www.freelancer.com/projects/{seo_url.lstrip('/')}"
                    tipo = "Hourly" if proj.get("type") == "hourly" else "Fixed-price"
                    vagas.append(Job(
                        titulo=titulo,
                        empresa="Cliente Freelancer.com",
                        local="Remote (Global)",
                        link=link,
                        site="Freelancer.com",
                        publicado_em=_formatar_data(proj.get("time_submitted")),
                        modalidade="Remoto",
                        salario=_formatar_budget(proj),
                        tipo_contrato=f"Freelance ({tipo})",
                        escopo_indefinido=True,
                        modalidade_verificada=True,
                        categoria_oferta="bico",
                    ))
                time.sleep(0.3)
            except (requests.RequestException, ValueError) as e:
                logger.warning(f"[Freelancer.com] Erro em '{termo}': {type(e).__name__}")
                falhas += 1

        logger.info(f"[Freelancer.com] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas

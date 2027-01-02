import html as html_lib
import re
from datetime import datetime, timezone

import requests

from core.job import Job, _normalizar
from core.logger import get_logger
from scrapers.base import BaseScraper

logger = get_logger()

_HEADERS = {"User-Agent": "JobRadar/2.0 (https://github.com/BPalhano)"}

_TERMOS_REMOTAR_PADRAO = [
    "python",
    "embedded",
    "c++",
    "firmware",
    "iot",
    "ia",
]


def _limpar_html(texto: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", texto or ""))).strip()


def _idade_iso(data_str: str) -> str:
    if not data_str:
        return ""
    try:
        dt = datetime.fromisoformat(data_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dias = (datetime.now(timezone.utc) - dt).days
        if dias <= 0:
            return "hoje"
        if dias == 1:
            return "ontem"
        return f"há {dias} dias"
    except ValueError:
        return ""


def _formatar_salario_remotar(sal: dict | None) -> str:
    """Remotar armazena valores em centavos (ex: 1560000 -> R$ 15.600)."""
    if not isinstance(sal, dict):
        return ""
    de_raw = sal.get("from") or 0
    ate_raw = sal.get("to") or 0
    if not de_raw and not ate_raw:
        return ""

    moeda = (sal.get("currency") or "BRL").upper()
    sufixo_map = {"monthly": "/mês", "yearly": "/ano", "hourly": "/hora"}
    sufixo = sufixo_map.get((sal.get("type") or "").lower(), "")

    def _fmt(centavos: int | float) -> str:
        val = int(round(float(centavos) / 100))
        return f"{val:,}".replace(",", ".") if moeda == "BRL" else f"{val:,}"

    prefixo = "R$" if moeda == "BRL" else moeda
    if de_raw and ate_raw and ate_raw != de_raw:
        return f"{prefixo} {_fmt(de_raw)} - {_fmt(ate_raw)}{sufixo}"
    val_unico = de_raw or ate_raw
    return f"{prefixo} {_fmt(val_unico)}{sufixo}"


class RemotarScraper(BaseScraper):
    """API JSON aberta do Remotar (https://api.remotar.com.br/jobs) —
    vagas remotas de tecnologia e startups no Brasil."""

    def __init__(self, termos_busca: list[str] | None = None):
        self.termos_busca = termos_busca or _TERMOS_REMOTAR_PADRAO

    def _consultas(self) -> list[str | None]:
        """Consulta feed recente + termos técnicos limpos (sem sufixos pj/remote)."""
        vistos: set[str] = set()
        consultas: list[str | None] = [None]
        for termo in self.termos_busca:
            limpo = re.sub(r"\b(?:pj|remote|remoto|startup)\b", "", termo, flags=re.IGNORECASE).strip()
            limpo_norm = _normalizar(limpo)
            if limpo and limpo_norm not in vistos and len(limpo) >= 2:
                vistos.add(limpo_norm)
                consultas.append(limpo)
            if len(consultas) >= 7:
                break
        return consultas

    def buscar_vagas(self) -> list[Job]:
        vagas: list[Job] = []
        ids_vistos: set[str] = set()

        for termo in self._consultas():
            params = {"page": 1}
            if termo:
                params["search"] = termo
            try:
                resp = requests.get("https://api.remotar.com.br/jobs", params=params, headers=_HEADERS, timeout=20)
                if resp.status_code != 200:
                    logger.warning(f"[Remotar] HTTP {resp.status_code} ao consultar API.")
                    continue
                dados = resp.json()
            except (requests.RequestException, ValueError) as e:
                logger.warning(f"[Remotar] Falha na API: {type(e).__name__}")
                continue

            for item in (dados.get("data") or []) if isinstance(dados, dict) else []:
                job_id = str(item.get("id") or "")
                if job_id and job_id in ids_vistos:
                    continue
                if item.get("expired") or item.get("active") is False:
                    continue

                titulo = (item.get("title") or "").strip()
                link = (item.get("externalLink") or "").strip()
                if not link and job_id:
                    link = f"https://remotar.com.br/job/{job_id}"
                if not titulo or not link:
                    continue
                if job_id:
                    ids_vistos.add(job_id)

                empresa_obj = item.get("company") if isinstance(item.get("company"), dict) else {}
                empresa = (
                    item.get("companyDisplayName")
                    or empresa_obj.get("name")
                    or "Não informado"
                ).strip()

                tipo_raw = (item.get("type") or "").lower()
                if tipo_raw == "remote":
                    modalidade = "Remoto"
                elif tipo_raw == "hybrid":
                    modalidade = "Híbrido"
                elif tipo_raw in ("onsite", "on-site"):
                    modalidade = "Presencial"
                else:
                    modalidade = ""

                cidade = (item.get("city") or "").strip()
                estado = (item.get("state") or "").strip()
                pais_obj = item.get("country") if isinstance(item.get("country"), dict) else {}
                pais = (pais_obj.get("name") or "").strip()
                partes_local = [p for p in (cidade, estado) if p]
                if partes_local:
                    local = ", ".join(partes_local)
                elif pais:
                    local = pais
                else:
                    local = "Remoto (Brasil)" if modalidade == "Remoto" else "Brasil"

                salario = _formatar_salario_remotar(item.get("jobSalary"))
                desc = _limpar_html(item.get("description") or "")
                sobre_empresa = _limpar_html(
                    item.get("companyDisplayAbout") or empresa_obj.get("about") or ""
                )
                porte = "Startup" if "startup" in _normalizar(f"{sobre_empresa} {desc}") else ""

                job = Job(
                    titulo=titulo,
                    empresa=empresa,
                    local=local,
                    link=link,
                    site="Remotar",
                    publicado_em=_idade_iso(item.get("createdAt") or ""),
                    modalidade=modalidade,
                    salario=salario,
                    modalidade_verificada=(modalidade == "Remoto"),
                    porte_empresa=porte,
                )
                if desc:
                    badge = "Remote" if modalidade == "Remoto" else ""
                    job.aplicar_verificacao_detalhe(desc, workplace_badge=badge)
                vagas.append(job)

        logger.info(f"[Remotar] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas

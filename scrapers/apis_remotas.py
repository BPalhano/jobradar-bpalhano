import html as html_lib
import re
from datetime import datetime, timezone

import requests

from core.job import Job, _normalizar
from core.logger import get_logger
from scrapers.base import BaseScraper

logger = get_logger()

_HEADERS = {"User-Agent": "JobRadar/2.0 (https://github.com/BPalhano)"}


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


def _idade_epoch(epoch: int | float | None) -> str:
    if not epoch:
        return ""
    try:
        dt = datetime.fromtimestamp(float(epoch), tz=timezone.utc)
        dias = (datetime.now(timezone.utc) - dt).days
        if dias <= 0:
            return "hoje"
        if dias == 1:
            return "ontem"
        return f"há {dias} dias"
    except (ValueError, OSError):
        return ""


def _get_json(url: str, nome: str, params: dict | None = None) -> dict | list | None:
    try:
        resp = requests.get(url, params=params, headers=_HEADERS, timeout=20)
        if resp.status_code != 200:
            logger.warning(f"[{nome}] HTTP {resp.status_code} ao consultar API.")
            return None
        return resp.json()
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"[{nome}] Falha na API: {type(e).__name__}")
        return None


class RemotiveScraper(BaseScraper):
    """API JSON aberta do Remotive (https://remotive.com/api/remote-jobs)."""

    def __init__(self, termos_busca: list[str]):
        self.termos_busca = termos_busca

    def buscar_vagas(self) -> list[Job]:
        dados = _get_json("https://remotive.com/api/remote-jobs", "Remotive", {"limit": 100})
        if not isinstance(dados, dict):
            return []

        vagas: list[Job] = []
        for item in dados.get("jobs") or []:
            titulo = (item.get("title") or "").strip()
            link = (item.get("url") or "").strip()
            if not titulo or not link:
                continue
            local = (item.get("candidate_required_location") or "Anywhere").strip() or "Anywhere"
            job = Job(
                titulo=titulo,
                empresa=(item.get("company_name") or "Não informado").strip(),
                local=local,
                link=link,
                site="Remotive",
                publicado_em=_idade_iso(item.get("publication_date", "")),
                modalidade="Remoto",
                salario=(item.get("salary") or "").strip(),
                tipo_contrato=(item.get("job_type") or "").strip(),
            )
            desc = _limpar_html(item.get("description") or "")
            tags_txt = " ".join(str(t) for t in (item.get("tags") or []) if t)
            detalhe = f"{desc} {tags_txt}".strip()
            if detalhe:
                job.aplicar_verificacao_detalhe(detalhe, workplace_badge="Remote")
            vagas.append(job)

        logger.info(f"[Remotive] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas


class ArbeitnowScraper(BaseScraper):
    """API JSON aberta do Arbeitnow (foco Europa + Remoto)."""

    def __init__(self, termos_busca: list[str]):
        self.termos_busca = termos_busca

    def buscar_vagas(self) -> list[Job]:
        dados = _get_json("https://www.arbeitnow.com/api/job-board-api", "Arbeitnow")
        if not isinstance(dados, dict):
            return []

        vagas: list[Job] = []
        for item in dados.get("data") or []:
            titulo = (item.get("title") or "").strip()
            link = (item.get("url") or "").strip()
            if not titulo or not link:
                continue
            remoto = bool(item.get("remote"))
            modalidade = "Remoto" if remoto else ""
            local = (item.get("location") or ("Remote" if remoto else "Europe")).strip()
            tipos = ", ".join(item.get("job_types") or [])
            job = Job(
                titulo=titulo,
                empresa=(item.get("company_name") or "Não informado").strip(),
                local=local,
                link=link,
                site="Arbeitnow",
                publicado_em=_idade_epoch(item.get("created_at")),
                modalidade=modalidade,
                tipo_contrato=tipos,
            )
            desc = _limpar_html(item.get("description") or "")
            tags_txt = " ".join(str(t) for t in (item.get("tags") or []) if t)
            detalhe = f"{desc} {tags_txt}".strip()
            if detalhe:
                job.aplicar_verificacao_detalhe(detalhe)
            vagas.append(job)

        logger.info(f"[Arbeitnow] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas


class JobicyScraper(BaseScraper):
    """API JSON aberta do Jobicy (https://jobicy.com/api/jobs)."""

    def __init__(self, termos_busca: list[str]):
        self.termos_busca = termos_busca

    def buscar_vagas(self) -> list[Job]:
        dados = _get_json("https://jobicy.com/api/jobs", "Jobicy", {"count": 50})
        if not isinstance(dados, dict):
            return []

        vagas: list[Job] = []
        for item in dados.get("jobs") or []:
            titulo = html_lib.unescape((item.get("jobTitle") or "").strip())
            link = (item.get("url") or "").strip()
            if not titulo or not link:
                continue
            local = (item.get("jobGeo") or "Anywhere").strip() or "Anywhere"
            tipos = ", ".join(item.get("jobType") or []) if isinstance(item.get("jobType"), list) else str(item.get("jobType") or "")
            job = Job(
                titulo=titulo,
                empresa=html_lib.unescape((item.get("companyName") or "Não informado").strip()),
                local=local,
                link=link,
                site="Jobicy",
                publicado_em=_idade_iso(item.get("pubDate", "")),
                modalidade="Remoto",
                tipo_contrato=tipos,
            )
            desc = _limpar_html(item.get("jobDescription") or item.get("jobExcerpt") or "")
            if desc:
                job.aplicar_verificacao_detalhe(desc, workplace_badge="Remote")
            vagas.append(job)

        logger.info(f"[Jobicy] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas


class HimalayasScraper(BaseScraper):
    """API JSON aberta do Himalayas (https://himalayas.app/jobs/api)."""

    def __init__(self, termos_busca: list[str]):
        self.termos_busca = termos_busca

    def buscar_vagas(self) -> list[Job]:
        dados = _get_json("https://himalayas.app/jobs/api", "Himalayas", {"limit": 50})
        if not isinstance(dados, dict):
            return []

        vagas: list[Job] = []
        for item in dados.get("jobs") or []:
            titulo = (item.get("title") or "").strip()
            link = (item.get("applicationLink") or item.get("guid") or "").strip()
            if not titulo or not link:
                continue
            restricoes = [str(r).strip() for r in (item.get("locationRestrictions") or []) if str(r).strip()]
            abertos_himalayas = {
                "brazil", "brasil", "latam", "latin america", "south america",
                "worldwide", "anywhere", "global",
            }
            local = ", ".join(restricoes) if restricoes else "Worldwide"
            restricao_geo = ""
            if restricoes and not ({_normalizar(r) for r in restricoes} & abertos_himalayas):
                # No Himalayas, locationRestrictions indica países exclusivos de residência.
                restricao_geo = f"Restrito a {', '.join(restricoes[:3])}"

            min_s, max_s = item.get("minSalary"), item.get("maxSalary")
            moeda = item.get("currency") or "USD"
            salario = ""
            if min_s and max_s:
                salario = f"{moeda} {int(min_s)} - {int(max_s)}"
            elif min_s:
                salario = f"{moeda} {int(min_s)}+"

            job = Job(
                titulo=titulo,
                empresa=(item.get("companyName") or "Não informado").strip(),
                local=local,
                link=link,
                site="Himalayas",
                publicado_em=_idade_epoch(item.get("pubDate")),
                modalidade="Remoto",
                salario=salario,
                tipo_contrato=(item.get("employmentType") or "").strip(),
                restricao_geografica=restricao_geo,
            )
            desc = _limpar_html(item.get("description") or item.get("excerpt") or "")
            cats_tags = " ".join(
                str(x) for x in ((item.get("categories") or []) + (item.get("tags") or [])) if x
            )
            detalhe = f"{desc} {cats_tags}".strip()
            if detalhe:
                job.aplicar_verificacao_detalhe(detalhe, workplace_badge="Remote")
            vagas.append(job)

        logger.info(f"[Himalayas] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas


class RemoteOKScraper(BaseScraper):
    """API JSON aberta do RemoteOK (https://remoteok.com/api)."""

    def __init__(self, termos_busca: list[str]):
        self.termos_busca = termos_busca

    def buscar_vagas(self) -> list[Job]:
        dados = _get_json("https://remoteok.com/api", "RemoteOK")
        if not isinstance(dados, list):
            return []

        vagas: list[Job] = []
        for item in dados[1:80]:
            if not isinstance(item, dict):
                continue
            titulo = (item.get("position") or "").strip()
            link = (item.get("url") or "").strip()
            if not titulo or not link:
                continue
            if link.startswith("/"):
                link = f"https://remoteok.com{link}"
            local = (item.get("location") or "Worldwide").strip() or "Worldwide"
            min_s, max_s = item.get("salary_min"), item.get("salary_max")
            salario = f"USD {int(min_s)} - {int(max_s)}" if min_s and max_s else ""

            job = Job(
                titulo=titulo,
                empresa=(item.get("company") or "Não informado").strip(),
                local=local,
                link=link,
                site="RemoteOK",
                publicado_em=_idade_iso(item.get("date", "")),
                modalidade="Remoto",
                salario=salario,
            )
            desc = _limpar_html(item.get("description") or "")
            tags_txt = " ".join(str(t) for t in (item.get("tags") or []) if t)
            detalhe = f"{desc} {tags_txt}".strip()
            if detalhe:
                job.aplicar_verificacao_detalhe(detalhe, workplace_badge="Remote")
            vagas.append(job)

        logger.info(f"[RemoteOK] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas


class HackerNewsScraper(BaseScraper):
    """Consulta comentários recentes de contratação/freelance via Algolia HN API."""

    def __init__(self, termos_busca: list[str]):
        vistos: set[str] = set()
        limpos: list[str] = []
        for t in termos_busca:
            tl = re.sub(r"\s+(?:remote|remoto|t[eé]l[eé]travail)\b", "", t, flags=re.IGNORECASE).strip()
            if tl and tl.lower() not in vistos:
                vistos.add(tl.lower())
                limpos.append(tl)
        self.termos_busca = limpos[:6]

    def buscar_vagas(self) -> list[Job]:
        vagas: list[Job] = []
        vistos: set[str] = set()
        for termo in self.termos_busca:
            dados = _get_json(
                "https://hn.algolia.com/api/v1/search_by_date",
                "HackerNews",
                {"query": f"{termo} remote", "tags": "comment", "hitsPerPage": 10},
            )
            if not isinstance(dados, dict):
                continue
            for hit in dados.get("hits") or []:
                oid = hit.get("objectID")
                story_title = (hit.get("story_title") or "").lower()
                if not oid or oid in vistos:
                    continue
                if "hiring" not in story_title and "freelance" not in story_title:
                    continue
                vistos.add(oid)
                texto = _limpar_html(hit.get("comment_text") or "")
                if not texto:
                    continue
                primeira_linha = texto.split(" | ")[0][:120]
                eh_freelance = "freelance" in story_title or "contractor" in texto.lower()
                job = Job(
                    titulo=primeira_linha,
                    empresa=(hit.get("author") or "HN Post").strip(),
                    local="Remote",
                    link=f"https://news.ycombinator.com/item?id={oid}",
                    site="Hacker News",
                    publicado_em=_idade_iso(hit.get("created_at", "")),
                    modalidade="Remoto",
                    escopo_indefinido=True,
                    modalidade_verificada=True,
                    categoria_oferta="bico" if eh_freelance else "permanente",
                )
                job.aplicar_verificacao_detalhe(texto)
                vagas.append(job)

        logger.info(f"[HackerNews] {len(vagas)} vaga(s) encontrada(s) no total")
        return vagas

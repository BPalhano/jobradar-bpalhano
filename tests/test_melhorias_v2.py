"""Testes das correções lógicas, verificação de modalidade do LinkedIn,
sistema de temperatura (0-100), digests 08h30/19h30 BRT, roteamento bico vs
posição, limpeza de chat e novos scrapers."""

from datetime import datetime, timedelta, timezone

import pytest

import main
from core.job import Job, extrair_escopo_remoto
from core.perfis import PERFIL_BR, PERFIL_INTL
from database.database import (
    iniciar_db,
    obter_mensagens_telegram,
    obter_top_vagas_ultimas_24h,
    registrar_mensagem_telegram,
    salvar_vaga,
)
from notifier.telegram import (
    _gerar_tags,
    limpar_chat_telegram,
    montar_digest_24h,
    notificar_vaga,
    processar_feedback_pendente,
)
from scrapers.apis_remotas import (
    ArbeitnowScraper,
    JobicyScraper,
    RemotiveScraper,
)
from scrapers.freelas99 import Freelas99Scraper
from scrapers.freelancer_intl import FreelancerIntlScraper
from scrapers.linkedin import verificar_detalhe_linkedin
from scrapers.workana import WorkanaScraper


# ---------------------------------------------------------------------------
# 1. LinkedIn Remote vs Hybrid & Falsos Positivos
# ---------------------------------------------------------------------------

def test_linkedin_detalhe_reclassifica_hibrido_oculto(monkeypatch):
    job = Job(
        titulo="Embedded Software Engineer",
        empresa="Wipro",
        local="Eindhoven, North Brabant, Netherlands",
        link="https://nl.linkedin.com/jobs/view/embedded-software-engineer-at-wipro-4495487858",
        site="LinkedIn Internacional",
        modalidade="Remoto",
    )
    assert job.combina_com(PERFIL_INTL.regras) is True

    class RespFake:
        status_code = 200
        text = '<div class="show-more-less-html__markup">Location: Netherlands (Hybrid) 3 days in office</div>'

    monkeypatch.setattr("scrapers.linkedin.requests.get", lambda *a, **kw: RespFake())
    status = verificar_detalhe_linkedin(job)

    assert status == "ok"
    assert job.modalidade == "Híbrido"
    assert job.modalidade_verificada is True
    assert job.combina_com(PERFIL_INTL.regras) is False


def test_hybrid_tecnico_nao_gera_falso_positivo_de_modalidade():
    job = Job(
        titulo="Embedded Engineer - Hybrid Electric Vehicle",
        empresa="OEM",
        local="Remote",
        link="https://example.com/job/hev",
        site="LinkedIn Internacional",
        modalidade="Remoto",
    )
    assert job.modalidade == "Remoto"
    job.aplicar_verificacao_detalhe("Work on hybrid powertrain and hybrid cloud telemetry.", workplace_badge="Remote")
    assert job.modalidade == "Remoto"
    assert job.modalidade_verificada is True


# ---------------------------------------------------------------------------
# 2. Correções lógicas: SDR, bordas de palavra, escopo, senioridade e temperatura
# ---------------------------------------------------------------------------

def test_sdr_telecom_nao_e_barrado_por_exclusao():
    job = Job(
        titulo="SDR Engineer (GNU Radio / RF)",
        empresa="Telecom Lab",
        local="Remote",
        link="https://example.com/job/sdr",
        site="LinkedIn Internacional",
        modalidade="Remoto",
    )
    assert job.combina_com(PERFIL_INTL.regras) is True
    assert job.combina_com(PERFIL_BR.regras) is True


def test_bordas_de_palavra_evitam_falso_positivo_ble_e_tags():
    job_flexible = Job(
        titulo="Flexible Marketing Coordinator",
        empresa="Foo",
        local="Remoto",
        link="https://example.com/job/flex",
        site="Gupy",
        modalidade="Remoto",
    )
    assert job_flexible.combina_com(PERFIL_BR.regras) is False

    job_perf = Job(
        titulo="High Performance C++ Embedded Engineer",
        empresa="Foo",
        local="Remoto",
        link="https://example.com/job/perf",
        site="Gupy",
        modalidade="Remoto",
    )
    tags = _gerar_tags(job_perf)
    assert "#RF" not in tags
    assert "#CPlusPlus" in tags


def test_escopo_remoto_reconhece_eu_eea_e_montreal():
    assert extrair_escopo_remoto("European Union", "Remoto") == {"Europa"}
    assert extrair_escopo_remoto("European Economic Area", "Remoto") == {"Europa"}
    assert extrair_escopo_remoto("Montreal", "Remoto") == {"Canadá"}


def test_temperatura_segmenta_modalidade_e_calibra_pleno():
    vaga_remota_verificada = Job(
        titulo="Embedded Firmware Engineer Pleno",
        empresa="Acme",
        local="Remote - United States",
        link="https://example.com/1",
        site="LinkedIn Internacional",
        publicado_em="hoje",
        modalidade="Remoto",
        salario="USD 5000 - 7000",
        tipo_contrato="Contractor",
        modalidade_verificada=True,
    )
    vaga_hibrida = Job(
        titulo="Embedded Firmware Engineer Pleno",
        empresa="Acme",
        local="Fortaleza, CE",
        link="https://example.com/2",
        site="LinkedIn",
        publicado_em="hoje",
        modalidade="Híbrido",
    )
    t_rem = vaga_remota_verificada.calcular_temperatura(PERFIL_INTL.regras)
    t_hib = vaga_hibrida.calcular_temperatura(PERFIL_BR.regras)

    assert t_rem.score >= 85
    assert t_rem.emoji == "🔥"
    assert t_rem.modalidade == 25
    assert t_hib.modalidade == 12
    assert t_rem.score > t_hib.score


def test_vaga_antiga_limitada_a_morna():
    antiga = Job(
        titulo="Embedded Systems Engineer Pleno",
        empresa="Acme",
        local="Remoto",
        link="https://example.com/old",
        site="Workana",
        publicado_em="há 5 meses",
        modalidade="Remoto",
        salario="USD 1000",
    )
    temp = antiga.calcular_temperatura(PERFIL_BR.regras)
    assert temp.score <= 67
    assert temp.nivel in ("Morna", "Fria")


# ---------------------------------------------------------------------------
# 3. Roteamento Bico vs Posição, Digest 08h30 / 19h30 BRT e Limpeza de Chat
# ---------------------------------------------------------------------------

def test_roteamento_apenas_bico_notifica_na_hora(tmp_path, monkeypatch):
    test_db = str(tmp_path / "jobs.db")
    monkeypatch.setattr("database.database.DB_PATH", test_db)
    iniciar_db()

    enviadas = []
    monkeypatch.setattr(main, "notificar_vaga", lambda j: enviadas.append(j.titulo) or True)

    posicao = Job(
        titulo="Embedded Systems Engineer",
        empresa="Empresa X",
        local="Remote",
        link="https://example.com/pos/1",
        site="Remotive",
        modalidade="Remoto",
        publicado_em="hoje",
        salario="USD 6000",
    )
    posicao.relevancia = posicao.pontuar_relevancia(PERFIL_INTL.regras)

    bico = Job(
        titulo="ESP32 BLE Firmware Project",
        empresa="Cliente Workana",
        local="Remoto (Mundial)",
        link="https://www.workana.com/job/esp32-ble",
        site="Workana",
        modalidade="Remoto",
        publicado_em="hoje",
        salario="USD 500",
    )
    bico.relevancia = bico.pontuar_relevancia(PERFIL_INTL.regras)

    ids, chaves = set(), set()
    estado = {"verificacoes": 0, "rate_limited": False}
    main._processar_candidata(posicao, PERFIL_INTL.regras, PERFIL_INTL, False, ids, chaves, estado)
    main._processar_candidata(bico, PERFIL_INTL.regras, PERFIL_INTL, False, ids, chaves, estado)

    # Posição é salva silenciosamente; apenas bico notifica imediatamente
    assert enviadas == ["ESP32 BLE Firmware Project"]

    top = obter_top_vagas_ultimas_24h(limite=10, temperatura_minima=45)
    assert len(top["permanente"]) == 1
    assert len(top["bico"]) == 1


def test_digest_duplo_manha_0830_e_noite_1930(tmp_path, monkeypatch):
    test_db = str(tmp_path / "jobs.db")
    monkeypatch.setattr("database.database.DB_PATH", test_db)
    iniciar_db()

    j_perm = Job(
        titulo="Embedded Systems Engineer",
        empresa="Bosch",
        local="Remoto",
        link="https://example.com/p",
        site="Remotive",
        modalidade="Remoto",
        relevancia=88,
    )
    j_bico = Job(
        titulo="Python DSP Script",
        empresa="Cliente",
        local="Remoto",
        link="https://www.workana.com/job/dsp",
        site="Workana",
        modalidade="Remoto",
        relevancia=76,
    )
    salvar_vaga(j_perm, perfil_chave="internacional", digest_pendente=True)
    salvar_vaga(j_bico, perfil_chave="brasil", digest_pendente=True)

    envios = []
    monkeypatch.setattr(main, "enviar_digest_24h", lambda p, b, titulo_periodo="": envios.append((titulo_periodo, len(p), len(b))) or True)

    class RelogioFake:
        def __init__(self, dt):
            self._dt = dt
        def now(self, tz=None):
            return self._dt

    fuso_brt = timezone(timedelta(hours=-3))
    # 08:20 BRT -> ainda antes das 08:30
    monkeypatch.setattr(main, "datetime", RelogioFake(datetime(2026, 12, 20, 8, 20, tzinfo=fuso_brt)))
    main._enviar_digest_24h()
    assert envios == []

    # 08:35 BRT -> dispara Digest da Manhã
    monkeypatch.setattr(main, "datetime", RelogioFake(datetime(2026, 12, 20, 8, 35, tzinfo=fuso_brt)))
    main._enviar_digest_24h()
    assert len(envios) == 1
    assert "Manhã" in envios[0][0]
    assert envios[0][1] == 1 and envios[0][2] == 1

    # 12:00 BRT -> já enviou manhã, não repete
    monkeypatch.setattr(main, "datetime", RelogioFake(datetime(2026, 12, 20, 12, 0, tzinfo=fuso_brt)))
    main._enviar_digest_24h()
    assert len(envios) == 1

    # 19:35 BRT -> dispara Digest Fim do Dia
    monkeypatch.setattr(main, "datetime", RelogioFake(datetime(2026, 12, 20, 19, 35, tzinfo=fuso_brt)))
    main._enviar_digest_24h()
    assert len(envios) == 2
    assert "Fim do Dia" in envios[1][0]


def test_montar_digest_24h_duas_secoes():
    msgs = montar_digest_24h(
        permanentes=[("Embedded Engineer", "Bosch", "https://a/1", 90, 0, "permanente", "Remoto", 1, "USD 7k", "LinkedIn", "internacional")],
        bicos=[("ESP32 Prototype", "Workana", "https://w/1", 82, 0, "bico", "Remoto", 1, "USD 600", "Workana", "brasil")],
        titulo_periodo="Digest da Manhã (08h30)",
    )
    assert len(msgs) == 1
    assert "Vagas Permanentes" in msgs[0]
    assert "Bicos &amp; Projetos" in msgs[0] or "Bicos & Projetos" in msgs[0]
    assert "90/100" in msgs[0]
    assert "82/100" in msgs[0]


def test_limpeza_chat_telegram_e_comando_barra_limpar(tmp_path, monkeypatch):
    test_db = str(tmp_path / "jobs.db")
    monkeypatch.setattr("database.database.DB_PATH", test_db)
    iniciar_db()

    registrar_mensagem_telegram(101, "999")
    registrar_mensagem_telegram(102, "999")
    assert len(obter_mensagens_telegram("999")) == 2

    chamadas = []
    monkeypatch.setattr("notifier.telegram.TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.setattr("notifier.telegram.TELEGRAM_CHAT_ID", "999")

    def fake_api(metodo, payload):
        chamadas.append((metodo, payload))
        if metodo == "getUpdates":
            return {"ok": True, "result": [{"update_id": 50, "message": {"chat": {"id": 999}, "text": "/limpar"}}]}
        if metodo == "deleteMessages":
            return {"ok": True, "result": True}
        return {"ok": True}

    monkeypatch.setattr("notifier.telegram._chamar_api_telegram", fake_api)
    monkeypatch.setattr("notifier.telegram.enviar_mensagem", lambda txt, **kw: chamadas.append(("sendMessage", txt)) or True)

    processar_feedback_pendente()
    assert any(m == "deleteMessages" for m, _ in chamadas)
    assert obter_mensagens_telegram("999") == []


# ---------------------------------------------------------------------------
# 4. Novos Scrapers & Limpeza de Termos
# ---------------------------------------------------------------------------

def test_workana_remove_sufixo_remote_dos_termos():
    s = WorkanaScraper(["embedded software engineer remote", "python remote", "python"])
    assert s.termos_busca == ["embedded software engineer", "python"]


def test_99freelas_parsear_html():
    html_sample = """
    <li class=" result-item " data-id="123" data-nome="Script Python IoT">
      <h1 class="title"><a href="/project/script-python-iot-123?fs=t">Script Python IoT</a></h1>
      <b class="datetime" cp-datetime="1797550844000"></b>
      <div class="item-text description formatted-text" data-content="Orçamento R$ 1.500 para script ESP32"></div>
    </li>
    """
    scraper = Freelas99Scraper(["python"])
    jobs = scraper._parsear_html(html_sample)
    assert len(jobs) == 1
    assert jobs[0].site == "99Freelas"
    assert jobs[0].categoria_oferta == "bico"
    assert jobs[0].modalidade == "Remoto"
    assert jobs[0].salario == "R$ 1.500"


def test_freelancer_intl_api_parser(monkeypatch):
    class RespFake:
        status_code = 200
        def json(self):
            return {
                "result": {
                    "projects": [{
                        "id": 99,
                        "title": "ESP32 Firmware & Python MQTT",
                        "seo_url": "embedded-systems/ESP32-Firmware-Python",
                        "budget": {"minimum": 500, "maximum": 1000},
                        "currency": {"code": "USD"},
                        "type": "fixed",
                        "time_submitted": 1797550844,
                    }]
                }
            }

    monkeypatch.setattr("scrapers.freelancer_intl.requests.get", lambda *a, **kw: RespFake())
    jobs = FreelancerIntlScraper(["esp32 remote"]).buscar_vagas()
    assert len(jobs) == 1
    assert jobs[0].site == "Freelancer.com"
    assert jobs[0].categoria_oferta == "bico"
    assert jobs[0].salario == "USD 500 - 1000"
    assert jobs[0].modalidade_verificada is True


def test_apis_remotas_parsers(monkeypatch):
    def fake_get_json(url, nome, params=None):
        if "remotive" in url:
            return {"jobs": [{"title": "Embedded Engineer", "url": "https://remotive.com/1", "company_name": "Acme", "candidate_required_location": "Worldwide", "salary": "$100k", "job_type": "full_time", "description": "100% remote"}]}
        if "arbeitnow" in url:
            return {"data": [{"title": "C++ Firmware Engineer", "url": "https://arbeitnow.com/1", "company_name": "EuroTech", "remote": True, "location": "Berlin", "job_types": ["full time"], "description": "Fully remote role"}]}
        if "jobicy" in url:
            return {"jobs": [{"jobTitle": "DSP Engineer", "url": "https://jobicy.com/1", "companyName": "SignalCo", "jobGeo": "Europe", "jobType": ["Contractor"], "jobDescription": "Remote contract"}]}
        return None

    monkeypatch.setattr("scrapers.apis_remotas._get_json", fake_get_json)
    assert len(RemotiveScraper(["embedded"]).buscar_vagas()) == 1
    assert len(ArbeitnowScraper(["firmware"]).buscar_vagas()) == 1
    j_jobicy = JobicyScraper(["dsp"]).buscar_vagas()
    assert len(j_jobicy) == 1
    assert j_jobicy[0].categoria_oferta == "bico"

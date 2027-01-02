"""Testes para vagas PJ/Startups no Brasil, CNAEs de prestação de serviços,
calibração de senioridade Pleno e tempo médio de espera até o aceite."""

from datetime import datetime, timedelta, timezone

import pytest

from core.job import Job
from core.perfis import PERFIL_BR
from database.database import (
    iniciar_db,
    obter_estatisticas_espera,
    registrar_aceite,
    registrar_candidatura,
    salvar_vaga,
)
from notifier.telegram import (
    _formatar_corpo_oferta,
    _gerar_tags,
    _parsear_callback_funil,
    _teclado_feedback,
    formatar_relatorio_espera,
    montar_digest_24h,
    processar_feedback_pendente,
)
from scrapers.programathor import ProgramathorScraper
from scrapers.remotar import RemotarScraper, _formatar_salario_remotar


# ---------------------------------------------------------------------------
# 1. CNAEs, Senioridade Pleno e Exclusão de Estágio
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("titulo, esperado", [
    # 6201-5/01: Desenvolvimento sob encomenda
    ("Desenvolvedor Back-end Python Pleno", True),
    # 6204-0/00: Consultoria em TI
    ("Consultor de Inteligência Artificial", True),
    ("Consultor IoT (ESP32 / LoRa)", True),
    # 6209-1/00: Sustentação / Manutenção técnica (sem abrir helpdesk N1/N2)
    ("Engenheiro de Sustentação", True),
    ("Suporte N1", False),
    ("Analista de Suporte Helpdesk", False),
    # 8599-6/04: Treinamento técnico
    ("Instrutor de Python", True),
    ("Instrutor de Sistemas Embarcados", True),
    ("Mentor de IA", True),
    # Estágio/Trainee excluídos no foco Pleno PJ
    ("Estágio em Sistemas Embarcados", False),
    ("Estagiário Python", False),
    ("Trainee C++", False),
])
def test_cnaes_e_exclusao_estagio(titulo, esperado):
    job = Job(
        titulo=titulo,
        empresa="Startup X",
        local="Remoto",
        link=f"https://example.com/{abs(hash(titulo))}",
        site="Programathor",
        modalidade="Remoto",
    )
    assert job.combina_com(PERFIL_BR.regras) is esperado


def test_pleno_tem_maior_pontuacao_tecnica_que_junior_e_senior():
    v_pleno = Job(
        titulo="Desenvolvedor Python",
        empresa="Startup A",
        local="Remoto",
        link="https://example.com/pleno",
        site="Programathor",
        modalidade="Remoto",
        senioridade_declarada="Pleno",
    )
    v_junior = Job(
        titulo="Desenvolvedor Python Júnior",
        empresa="Startup A",
        local="Remoto",
        link="https://example.com/jr",
        site="Programathor",
        modalidade="Remoto",
    )
    v_senior = Job(
        titulo="Desenvolvedor Python Sênior",
        empresa="Startup A",
        local="Remoto",
        link="https://example.com/sr",
        site="Programathor",
        modalidade="Remoto",
    )
    assert v_pleno.senioridade == "Pleno"
    assert v_pleno.pontuar_relevancia(PERFIL_BR.regras) > v_junior.pontuar_relevancia(PERFIL_BR.regras)
    assert v_pleno.pontuar_relevancia(PERFIL_BR.regras) > v_senior.pontuar_relevancia(PERFIL_BR.regras)


# ---------------------------------------------------------------------------
# 2. Scrapers de Startups / PJ no Brasil (Programathor e Remotar)
# ---------------------------------------------------------------------------

def test_programathor_parsear_html_startup_pj_pleno():
    html_sample = """
    <div class="cell-list min-height-180">
      <a href="/jobs/34001-desenvolvedor-python-pleno">
        <div class="row">
          <div class="col-sm-9">
            <div class="cell-list-content">
              <h3 class="text-24">Desenvolvedor(a) Back-end Python Pleno</h3>
              <div class='cell-list-content-icon'>
                <span><i class='fa fa-briefcase'></i>EdgeStart Labs</span>
                <span><i class='fas fa-map-marker-alt'></i>Remoto</span>
                <span><i class='fa fa-building'></i>Startup</span>
                <span><i class='far fa-chart-bar'></i>Pleno</span>
                <span><i class='far fa-file-alt'></i>PJ</span>
                <span><i class='far fa-money-bill-alt'></i>R$ 10.000 - R$ 14.000</span>
              </div>
            </div>
          </div>
        </div>
      </a>
    </div>
    """
    jobs = ProgramathorScraper()._parsear_html(html_sample)
    assert len(jobs) == 1
    j = jobs[0]
    assert j.site == "Programathor"
    assert j.empresa == "EdgeStart Labs"
    assert j.modalidade == "Remoto"
    assert j.modalidade_verificada is True
    assert j.porte_empresa == "Startup"
    assert j.eh_startup is True
    assert j.senioridade == "Pleno"
    assert j.tipo_contrato == "PJ / B2B"
    assert j.categoria_oferta == "bico"
    assert "R$ 10.000" in j.salario
    assert j.combina_com(PERFIL_BR.regras) is True
    assert "#Startup" in _gerar_tags(j)
    assert "#PJ" in _gerar_tags(j)


def test_remotar_salario_centavos_e_api_parser(monkeypatch):
    assert _formatar_salario_remotar({"from": 1560000, "to": 1800000, "currency": "BRL", "type": "monthly"}) == "R$ 15.600 - 18.000/mês"

    class RespFake:
        status_code = 200
        def json(self):
            return {
                "data": [{
                    "id": 999,
                    "title": "Engenheiro de Sistemas Embarcados Pleno",
                    "company": {"name": "IoT Startup BR", "about": "Startup de hardware IoT"},
                    "type": "remote",
                    "city": "Fortaleza",
                    "state": "CE",
                    "createdAt": datetime.now(timezone.utc).isoformat(),
                    "externalLink": "https://iotstartup.example/vaga/999",
                    "description": "Contratação PJ. Desenvolvimento C++ e FreeRTOS.",
                    "jobSalary": {"from": 1200000, "to": 1500000, "currency": "BRL", "type": "monthly"},
                }]
            }

    monkeypatch.setattr("scrapers.remotar.requests.get", lambda *a, **kw: RespFake())
    jobs = RemotarScraper(["embedded"]).buscar_vagas()
    assert len(jobs) == 1
    j = jobs[0]
    assert j.site == "Remotar"
    assert j.eh_startup is True
    assert j.tipo_contrato == "PJ / B2B"
    assert j.categoria_oferta == "bico"
    assert j.salario == "R$ 12.000 - 15.000/mês"
    assert j.combina_com(PERFIL_BR.regras) is True


# ---------------------------------------------------------------------------
# 3. Tempo Médio de Espera até o Aceite & Interação Telegram
# ---------------------------------------------------------------------------

def test_db_tempo_medio_espera_para_aceite(tmp_path, monkeypatch):
    test_db = str(tmp_path / "espera.db")
    monkeypatch.setattr("database.database.DB_PATH", test_db)
    iniciar_db()

    j1 = Job(
        titulo="Desenvolvedor Python Pleno",
        empresa="Startup Alpha",
        local="Remoto",
        link="https://programathor.com.br/jobs/1",
        site="Programathor",
        modalidade="Remoto",
        tipo_contrato="PJ / B2B",
        porte_empresa="Startup",
    )
    j2 = Job(
        titulo="Engenheiro IoT Pleno",
        empresa="Startup Alpha",
        local="Remoto",
        link="https://programathor.com.br/jobs/2",
        site="Programathor",
        modalidade="Remoto",
        tipo_contrato="PJ / B2B",
        porte_empresa="Startup",
    )
    j3 = Job(
        titulo="Engenheiro de Firmware",
        empresa="Empresa Beta",
        local="Remoto",
        link="https://gupy.io/jobs/3",
        site="Gupy",
        modalidade="Remoto",
    )
    salvar_vaga(j1, perfil_chave="brasil")
    salvar_vaga(j2, perfil_chave="brasil")
    salvar_vaga(j3, perfil_chave="brasil")

    t0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    assert registrar_candidatura(j1.id, t0.isoformat()) is True
    assert registrar_candidatura(j2.id, t0.isoformat()) is True
    assert registrar_candidatura(j3.id, t0.isoformat()) is True

    # j1 aceita em 10 dias, j2 aceita em 20 dias; j3 fica em aberto
    d1 = registrar_aceite(j1.id, (t0 + timedelta(days=10)).isoformat())
    d2 = registrar_aceite(j2.link, (t0 + timedelta(days=20)).isoformat())
    assert d1 == pytest.approx(10.0)
    assert d2 == pytest.approx(20.0)

    stats = obter_estatisticas_espera("Startup Alpha")
    assert stats["geral_amostras"] == 2
    assert stats["geral_media_dias"] == pytest.approx(15.0)
    assert stats["pj_amostras"] == 2
    assert stats["pj_media_dias"] == pytest.approx(15.0)
    assert stats["empresa_amostras"] == 2
    assert stats["empresa_media_dias"] == pytest.approx(15.0)
    assert stats["em_aberto_count"] == 1
    assert stats["por_empresa"][0][0] == "Startup Alpha"

    corpo = _formatar_corpo_oferta(j1)
    assert "Espera p/ aceite:" in corpo
    assert "~15.0 dia(s) nesta empresa (n=2)" in corpo
    assert "Startup" in corpo

    rel = formatar_relatorio_espera(stats)
    assert "~15.0 dia(s)" in rel
    assert "Startup Alpha" in rel

    digest = montar_digest_24h(
        permanentes=[],
        bicos=[("Desenvolvedor Python Pleno", "Startup Alpha", j1.link, 80, 0, "bico", "Remoto", 1, "", "Programathor", "brasil")],
        resumo_espera="Espera média p/ aceite: ~15.0 dia(s) (n=2)",
    )
    assert "Espera média p/ aceite: ~15.0 dia(s) (n=2)" in digest[0]


def test_telegram_funil_e_comando_espera(tmp_path, monkeypatch):
    test_db = str(tmp_path / "tg_espera.db")
    monkeypatch.setattr("database.database.DB_PATH", test_db)
    iniciar_db()

    j = Job(
        titulo="Consultor Edge AI",
        empresa="Startup <Z>",
        local="Remoto",
        link="https://example.com/edge-ai",
        site="Remotar",
        modalidade="Remoto",
        tipo_contrato="PJ / B2B",
    )
    salvar_vaga(j, perfil_chave="brasil")

    teclado = _teclado_feedback(j.id)
    assert len(teclado["inline_keyboard"]) == 2
    for row in teclado["inline_keyboard"]:
        for btn in row:
            assert len(btn["callback_data"].encode("utf-8")) <= 64

    assert _parsear_callback_funil(f"st|cand|{j.id}") == (j.id, "cand")
    assert _parsear_callback_funil(f"st|aceite|{j.id}") == (j.id, "aceite")
    assert _parsear_callback_funil("st|ok|-") is None

    chamadas = []
    monkeypatch.setattr("notifier.telegram.TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.setattr("notifier.telegram.TELEGRAM_CHAT_ID", "999")

    def fake_api(metodo, payload):
        chamadas.append((metodo, payload))
        if metodo == "getUpdates":
            return {
                "ok": True,
                "result": [
                    {
                        "update_id": 1,
                        "callback_query": {
                            "id": "cb1",
                            "data": f"st|cand|{j.id}",
                            "message": {"chat": {"id": 999}, "message_id": 10},
                        },
                    },
                    {
                        "update_id": 2,
                        "callback_query": {
                            "id": "cb2",
                            "data": f"st|aceite|{j.id}",
                            "message": {"chat": {"id": 999}, "message_id": 10},
                        },
                    },
                    {
                        "update_id": 3,
                        "message": {"chat": {"id": 999}, "text": "/espera"},
                    },
                ],
            }
        return {"ok": True}

    enviadas = []
    monkeypatch.setattr("notifier.telegram._chamar_api_telegram", fake_api)
    monkeypatch.setattr("notifier.telegram.enviar_mensagem", lambda txt, **kw: enviadas.append(txt) or True)

    processar_feedback_pendente()
    assert any("Startup &lt;Z&gt;" in m for m in enviadas)
    assert any("Tempo Médio de Espera p/ Aceite" in m for m in enviadas)


# ---------------------------------------------------------------------------
# 4. Filtro de Restrição Geográfica (US only na descrição/tags/Himalayas)
# ---------------------------------------------------------------------------

def test_rejeita_us_only_na_descricao_ou_tags_mesmo_com_local_worldwide():
    from core.perfis import PERFIL_INTL
    from notifier.telegram import _etiqueta_modalidade_job

    vaga_ww = Job(
        titulo="Entry Level AI Engineer",
        empresa="Red Hawk Technologies",
        local="Worldwide",
        link="https://himalayas.app/companies/red-hawk-technologies/jobs/entry-level-ai-engineer",
        site="Himalayas",
        modalidade="Remoto",
    )
    assert vaga_ww.combina_com(PERFIL_INTL.regras) is True

    # Quando a descrição/tags revelam "US only", deve ser barrada
    vaga_ww.aplicar_verificacao_detalhe(
        "Remote position. Tags: AI, Python, US only. Candidates must reside in the United States.",
        workplace_badge="Remote",
    )
    assert vaga_ww.restricao_geografica != ""
    assert vaga_ww.combina_com(PERFIL_INTL.regras) is False

    # W2 only / Security clearance / UK only também devem barrar
    for texto in (
        "W2 only, no C2C.",
        "Active Secret Clearance required.",
        "UK only - must be based in the United Kingdom.",
    ):
        j = Job(
            titulo="Embedded Firmware Engineer",
            empresa="Tech",
            local="Remote",
            link=f"https://example.com/{abs(hash(texto))}",
            site="LinkedIn Internacional",
            modalidade="Remoto",
        )
        j.aplicar_verificacao_detalhe(texto, workplace_badge="Remote")
        assert j.combina_com(PERFIL_INTL.regras) is False

    # Vaga genuinamente global/LATAM passa e indica alcance claro no Telegram
    j_global = Job(
        titulo="AI Engineer Pleno",
        empresa="RemoteCo",
        local="Worldwide",
        link="https://example.com/global-ai",
        site="Himalayas",
        modalidade="Remoto",
    )
    j_global.aplicar_verificacao_detalhe("Work from anywhere in the world. Contractor B2B.", workplace_badge="Remote")
    assert j_global.combina_com(PERFIL_INTL.regras) is True
    assert "Global" in _etiqueta_modalidade_job(j_global)
    assert "#Global" in _gerar_tags(j_global)


def test_himalayas_location_restrictions_bloqueia_eua_e_aceita_brasil(monkeypatch):
    from core.perfis import PERFIL_INTL
    from scrapers.apis_remotas import HimalayasScraper

    monkeypatch.setattr(
        "scrapers.apis_remotas._get_json",
        lambda *a, **kw: {
            "jobs": [
                {
                    "title": "Entry Level AI Engineer",
                    "companyName": "Red Hawk Technologies",
                    "locationRestrictions": ["United States"],
                    "guid": "https://himalayas.app/companies/red-hawk-technologies/jobs/entry-level-ai-engineer",
                    "description": "Remote AI Engineer.",
                    "categories": ["US only"],
                },
                {
                    "title": "AI Engineer Pleno",
                    "companyName": "Global Tech",
                    "locationRestrictions": ["Brazil"],
                    "guid": "https://himalayas.app/companies/global-tech/jobs/ai-engineer-pleno",
                    "description": "Remote in Brazil.",
                },
            ]
        },
    )

    jobs = HimalayasScraper(["ai engineer"]).buscar_vagas()
    assert len(jobs) == 2
    assert jobs[0].combina_com(PERFIL_INTL.regras) is False
    assert jobs[1].combina_com(PERFIL_INTL.regras) is True
    assert jobs[1].rotulo_alcance_remoto == "🇧🇷 Brasil"


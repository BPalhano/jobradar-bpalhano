
import os
from dotenv import load_dotenv

load_dotenv()

# Cargo forte: título que só existe em vaga de sistemas embarcados, firmware,
# telecomunicações, C++, DSP e IA embarcada.
KEYWORDS_CARGO_FORTE = [
    # Em Português
    "Engenheiro de Sistemas Embarcados",
    "Engenheira de Sistemas Embarcados",
    "Engenheiro de Firmware",
    "Engenheira de Firmware",
    "Desenvolvedor de Firmware",
    "Desenvolvedora de Firmware",
    "Desenvolvedor C++",
    "Desenvolvedora C++",
    "Desenvolvedor C/C++",
    "Desenvolvedor C",
    "Desenvolvedora C",
    "Engenheiro de Software Embarcado",
    "Desenvolvedor de Software Embarcado",
    "Desenvolvedor Embarcados",
    "Engenheiro de Telecomunicações",
    "Engenheira de Telecomunicações",
    "Engenheiro de Telecom",
    "Engenheiro de DSP",
    "Engenheiro de Processamento de Sinais",
    "Engenheiro de IA Embarcada",
    "Engenheiro Edge AI",
    "Engenheiro TinyML",
    "Engenheiro de Visão Computacional",
    "Engenheiro IoT",
    "Desenvolvedor IoT",
    # Em Inglês (muito comum em anúncios de tecnologia no Brasil)
    "Embedded Systems Engineer",
    "Embedded Software Engineer",
    "Firmware Engineer",
    "Embedded Firmware Engineer",
    "Embedded Engineer",
    "C++ Developer",
    "C++ Software Engineer",
    "C/C++ Developer",
    "DSP Engineer",
    "Wireless Engineer",
    "Edge AI Engineer",
    "Computer Vision Engineer",
    "IoT Engineer",
    "Python Developer",
    "Desenvolvedor Python",
    "Desenvolvedor Back-end Python",
    "Desenvolvedor Backend Python",
    "Python Backend Developer",
    "AI Engineer",
    "Engenheiro de IA",
    "Machine Learning Engineer",
    "Tradutor Técnico",
    "Technical Translator",
    # CNAEs 6204-0/00 (Consultoria), 6201-5/01 (Dev sob encomenda),
    # 6209-1/00 (Sustentação técnica), 8599-6/04 (Treinamento técnico)
    "Especialista em Sistemas Embarcados",
    "Consultor de Sistemas Embarcados",
    "Consultor de Telecomunicações",
    "Consultor de Inteligência Artificial",
    "Consultor Edge AI",
    "Consultor IoT",
    "AI Consultant",
    "Engenheiro de Sustentação",
    "Desenvolvedor de Sustentação",
    "Instrutor de Python",
    "Instrutor de IA",
    "Instrutor de Sistemas Embarcados",
    "Instrutor de IoT",
    "Instrutor de Programação",
    "Instrutor Técnico",
    "Technical Trainer",
    "AI Trainer",
    "Mentor Técnico",
]

# Cargo ambíguo: título que exige qualificador de tecnologia para confirmar o perfil.
KEYWORDS_CARGO_AMBIGUO = [
    "Desenvolvedor",
    "Desenvolvedora",
    "Developer",
    "Dev",
    "Engenheiro de Software",
    "Software Engineer",
    "Engenheiro",
    "Engenheira",
    "Engineer",
    "Pesquisador",
    "Researcher",
    "Consultor",
    "Consultora",
    "Consultant",
    "Instrutor",
    "Instrutora",
    "Instructor",
    "Trainer",
    "Mentor",
    "Mentora",
    "Professor",
    "Professora",
    "Sustentação",
    "Manutenção",
]

# Termo que precisa aparecer junto no título quando o cargo for ambíguo.
QUALIFICADORES_DADOS = [
    "embarcados",
    "embedded",
    "firmware",
    "c++",
    "c",
    "dsp",
    "telecom",
    "telecomunicacoes",
    "5g",
    "6g",
    "wireless",
    "rf",
    "iot",
    "freertos",
    "rtos",
    "microcontrolador",
    "microcontroller",
    "esp32",
    "stm32",
    "arm",
    "nxp",
    "sdr",
    "gnuradio",
    "visao computacional",
    "computer vision",
    "edge ai",
    "tinyml",
    "deep learning",
    "machine learning",
    "ia",
    "ai",
    "llm",
    "rag",
    "python",
    "fpga",
    "vhdl",
    "traducao",
    "translation",
    "localization",
    "localizacao",
]

# Ferramenta que aparece como núcleo do título.
FERRAMENTAS_TITULO = [
    "C++",
    "C/C++",
    "FreeRTOS",
    "RTOS",
    "Embedded Linux",
    "Linux Embarcado",
    "ESP32",
    "STM32",
    "ARM",
    "Microcontroller",
    "Microcontrolador",
    "VHDL",
    "FPGA",
    "DSP",
    "5G",
    "6G",
    "SDR",
    "GNURadio",
    "PyTorch",
    "TensorFlow",
    "Edge AI",
    "Computer Vision",
    "IoT",
    "Bluetooth",
    "BLE",
]

# Palavra de cargo que confirma que a vaga de ferramenta é de engenharia/dev.
QUALIFICADORES_CARGO = [
    "desenvolvedor",
    "developer",
    "dev",
    "programador",
    "engenheiro",
    "engineer",
    "ingenieur",
    "pesquisador",
    "junior",
    "jr",
    "pleno",
    "especialista",
    "consultor",
    "consultant",
    "instrutor",
    "instructor",
    "trainer",
    "mentor",
    "sustentacao",
    "architect",
    "arquiteto",
    "desenvolvimento",
    "development",
    "programacao",
    "projeto",
    "project",
    "prototipo",
    "freelance",
    "freelancer",
    "contractor",
    "tradutor",
    "translator",
    "localization",
    "annotator",
]

# Palavras que eliminam a vaga imediatamente (evita suporte operacional, vendas, estágio, etc.)
# Nota: "sdr" removido porque colide com Software Defined Radio (Telecom/RF).
PALAVRAS_EXCLUSAO = [
    "estagio",
    "estagiario",
    "estagiaria",
    "intern",
    "internship",
    "trainee",
    "suporte",
    "helpdesk",
    "help desk",
    "service desk",
    "comercial",
    "vendas",
    "sdr vendas",
    "sales development representative",
    "bdr",
    "marketing",
    "design grafico",
    "designer grafico",
    "graphic design",
    "ui/ux",
    "web design",
    "atendimento",
    "telemarketing",
    "recursos humanos",
    "rh",
    "infraestrutura",
    "infra",
    "field service",
    "n1",
    "n2",
    "operacional",
    "administrativo",
    "financeiro",
    "contabil",
    "contabilidade",
    "juridico",
    "advogado",
    "compras",
    "almoxarifado",
    "logistica",
    "dp",
    "departamento pessoal",
    "recepcao",
    "recepcionista",
    "wordpress",
    "php",
]

KEYWORDS = KEYWORDS_CARGO_FORTE + KEYWORDS_CARGO_AMBIGUO

TERMOS_CARGO_EXTRA = [
    "sistemas embarcados",
    "desenvolvedor firmware",
    "desenvolvedor c++",
    "engenheiro telecomunicacoes",
    "engenheiro telecom",
    "embedded software",
    "freertos",
    "esp32",
    "stm32",
    "processamento de sinais",
    "dsp",
    "visao computacional",
    "edge ai",
    "iot",
    "tinyml",
    # Buscas focadas em PJ / Startups no Brasil / CNAEs
    "desenvolvedor c++ pj",
    "engenheiro embarcados pj",
    "desenvolvedor firmware pj",
    "desenvolvedor python pj",
    "engenheiro ia pj",
    "ai engineer pj",
    "iot pj",
    "startup python",
    "startup embedded",
    "startup ia",
    "consultor ia",
    "instrutor python",
]

# Usa apenas KEYWORDS_CARGO_FORTE + TERMOS_CARGO_EXTRA para não gastar ciclos com
# termos genéricos soltos de KEYWORDS_CARGO_AMBIGUO (ex: "dev", "professor").
TERMOS_CARGO = sorted(set(k.lower() for k in KEYWORDS_CARGO_FORTE) | set(TERMOS_CARGO_EXTRA))

TERMOS_FERRAMENTA = [
    "c++",
    "freertos",
    "esp32",
    "stm32",
    "arm",
    "dsp",
    "5g",
    "sdr",
    "embedded linux",
    "pytorch",
]

TERMOS_BUSCA = list(dict.fromkeys(TERMOS_CARGO + TERMOS_FERRAMENTA))

TERMOS_POR_CICLO = 10

# Onde vaga HIBRIDA ou PRESENCIAL é aceita (mais "Remoto").
CIDADES = [
    "Remoto",
    "Fortaleza",
    "Caucaia",
    "Eusébio",
    "Maracanaú",
    "Ceará",
]

# MEDIDO: "Data Analyst @ Lisboa" e "Analista de Datos @ Madrid" reprovavam
# na localização, não no cargo — CIDADES acima é whitelist só de cidade
# brasileira, e a expansão de LOCATIONS_LINKEDIN pra Argentina/Chile (ver
# abaixo) passou a trazer vaga presencial/híbrida em Portugal/Espanha de
# vez em quando junto. Lista SEPARADA (não misturada em CIDADES, que
# continua só-Brasil de propósito — ver decisão registrada na criação do
# config_intl.py) com toggle próprio, pra dar pra ligar/desligar esse eixo
# sem mexer no resto do filtro. Canônica aqui porque config_intl.py já
# importa de config.py (não o contrário) — o pipeline internacional reusa
# essa mesma lista em vez de manter uma cópia (risco de divergir, mesmo
# motivo da unificação de _contem_termo/_tem_termo).
CIDADES_EUROPA_IBERICA = [
    "Portugal",
    "Lisboa",
    "Porto",
    "Braga",
    "Espanha",
    "España",
    "Spain",
    "Madrid",
    "Barcelona",
    "Valencia",
]

# Toggle independente do ATIVAR_EIXO_IBERICO de config_intl.py — são dois
# eixos diferentes (esse aqui é do pipeline BR/main.py, aquele é do
# pipeline internacional/main_intl.py), cada um com seu próprio liga/
# desliga, mesmo compartilhando a mesma lista de cidades acima.
#
# DESLIGADO: do mercado internacional, só interessa vaga remota — vaga
# presencial/híbrida em Lisboa/Madrid (o que esse eixo notifica, marcada
# "exploratória") não é o que o usuário quer. CIDADES_EUROPA_IBERICA
# continua definida (não precisa apagar) pra caso o eixo volte a ser
# ligado depois — só o toggle muda.
ATIVAR_EIXO_IBERICO_BR = False

# LinkedInScraper é a única fonte do pipeline BR que também alcança vaga
# fora do Brasil (as outras são portais brasileiros) — mas até aqui rodava
# só com location=Brasil fixo no código (scrapers/linkedin.py:88), então
# essa "porta pra fora" nunca era usada.
#
# Mercado "casa": busca modalidade completa (presencial/híbrida + remoto),
# porque o usuário mora aqui e vaga local de verdade interessa.
LOCATIONS_LINKEDIN = ["Brasil"]

# Mercados adicionais: só busca REMOTA (f_WT=2) — vaga presencial/híbrida
# num país onde o usuário não mora não serve, então nem faz sentido gastar
# a passada nacional ali (era puro desperdício: Argentina/Chile já rodavam
# as duas passadas antes, mas a nacional nunca batia em CIDADES mesmo,
# que é só cidade brasileira). Espanhol ou português — mesmo critério do
# pipeline internacional. Lista reaproveita exatamente os países já usados
# e testados ao vivo no endpoint do LinkedIn em config_intl.py
# (LOCATIONS_INTL) — evita arriscar nome de país nunca testado (grafia
# errada ou região que o LinkedIn não resolve como location de verdade,
# como já visto com "LATAM"/"Latin America").
# Mercados adicionais: desativados no pipeline Brasil (foco 100% nacional).
LOCATIONS_LINKEDIN_REMOTO_APENAS = []

# MEDIDO: a passada nacional acima (location="Brasil") varre o país inteiro
# e só sobra o que bate em CIDADES depois do filtro — pra termo concorrido
# em SP/RJ/MG (a maioria), as 3 páginas (30 resultados) nunca chegam numa
# vaga de cidade menor do Nordeste, porque o volume dos polos maiores
# ocupa tudo antes. Testado ao vivo: página 1 de "analista de dados" em
# Brasil inteiro veio 100% São Paulo/Curitiba/Brasília, nenhuma do
# Nordeste. Busca ESPECÍFICA por cidade não depende de volume nacional —
# o próprio location= do LinkedIn já restringe o resultado à cidade, então
# funciona mesmo quando SP/RJ dominam o termo. "Remoto" (item de CIDADES)
# não é local de busca de verdade — sai da lista, já coberto pela passada
# remoto=True de LOCATIONS_LINKEDIN acima.
LOCATIONS_LINKEDIN_CIDADES_PRESENCIAL = [c for c in CIDADES if c != "Remoto"]

# Mercado que a vaga remota precisa aceitar pra contar.
# Foco exclusivo em vagas remotas no Brasil.
MERCADOS_REMOTO_ACEITOS = ["Brasil"]

INTERVALO_MINUTOS = int(os.getenv("INTERVALO_MINUTOS", 180))

# Sistema de Temperatura (0–100):
# - >= 45 (Morna+) entra no banco e nos digests (08:30 e 19:30 BRT).
# - < 45 (Fria) é arquivada silenciosamente no banco (sem notificar).
# - Bicos >= 55 notificam imediatamente durante o ciclo periódico.
LIMIAR_TEMPERATURA_MINIMA = int(os.getenv("LIMIAR_TEMPERATURA_MINIMA", 45))
LIMIAR_BICO_IMEDIATO = int(os.getenv("LIMIAR_BICO_IMEDIATO", 55))
LIMIAR_DIGEST_IMEDIATO = int(os.getenv("LIMIAR_DIGEST_IMEDIATO", 68))

# Horários BRT (UTC-3) dos dois digests diários (Top 10 das últimas 24h)
DIGEST_MANHA_BRT = (8, 30)
DIGEST_NOITE_BRT = (19, 30)
DIGEST_HORA_UTC = 11  # mantido para compatibilidade legada (08:30 BRT ~ 11:30 UTC)

# Retenção máxima de mensagens no chat do Telegram (limpeza automática a cada N dias)
LIMPAR_CHAT_DIAS = int(os.getenv("LIMPAR_CHAT_DIAS", 30))

# Modalidades aceitas no perfil Brasil (Remoto nacional + Híbrido/Presencial no Ceará)
MODALIDADES_ACEITAS_BR = ["Remoto", "Híbrido", "Presencial", ""]

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# Caminho ancorado na RAIZ do projeto, não na pasta deste arquivo.
#
# MEDIDO: o commit b8227b0 ("Reorganiza raiz: ... -> core/") moveu este
# config.py da raiz pra core/. Como DB_PATH era relativo a __file__, o
# banco se mudou junto, em silêncio: data/jobs.db virou core/data/jobs.db.
# Efeito real, confirmado em disco e no jobradar.log:
#   - data/jobs.db (1.080 vagas, versionado) ficou órfão;
#   - core/data/jobs.db nasceu vazio, então iniciar_db() passou a abortar
#     por BancoVazioSuspeito em toda execução local;
#   - no GitHub Actions a pasta core/data/ não existe no repositório, então
#     o banco era recriado do zero a cada run — toda vaga virava "nova"
#     (renotificação a cada 3h), o rodízio de termos travava no offset 0
#     (só os 10 primeiros de 44 termos eram buscados), a fila do digest era
#     descartada e o heartbeat saía a cada ciclo em vez de 1x/dia;
#   - o passo "git add data/jobs.db" do workflow não via mudança nenhuma
#     ("Nada novo pra commitar"), então o estado nunca mais persistiu.
#
# _RAIZ_PROJETO sobe um nível a partir de core/, então o caminho deixa de
# depender de onde este arquivo mora — mover config.py de novo não move
# mais o banco junto. Coberto por tests/test_db_path.py, pra uma
# reorganização futura quebrar o teste em vez da produção.
#
# JOBRADAR_DB_PATH existe pra apontar um banco descartável em teste/
# experimento sem risco de escrever no banco real.
_RAIZ_PROJETO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.getenv("JOBRADAR_DB_PATH") or os.path.join(_RAIZ_PROJETO, "data", "jobs.db")
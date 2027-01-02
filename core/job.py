from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit
import hashlib
import re
import unicodedata


def _normalizar(texto: str) -> str:
    """Minúsculo e sem acento, pra comparação não depender de site nenhum
    escrever "Maceio"/"Maceió", "e-commerce"/"ecommerce" etc. de forma
    diferente da nossa lista de keywords/cidades."""
    sem_acento = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in sem_acento if not unicodedata.combining(c))


def _contem_termo(termo: str, texto: str, aceitar_plural: bool = False) -> bool:
    """Substring com borda de palavra/token, não substring cru.

    Evita falsos positivos como "bi" dentro de "bilíngue", "ble" dentro de
    "flexible", "arm" dentro de "smart", "rf" dentro de "performance".

    Para termos com pontuação final (ex: "c++", "c/c++"), só aplica (?!\\w)
    quando o último caractere do termo é alfanumérico (\\w), permitindo casar
    "c++20" enquanto mantém borda esquerda em "c". Termos de 1 caractere
    (ex: "c") nunca ganham sufixo plural "s?".
    """
    if not termo:
        return False
    prefixo = r"(?<!\w)" if (termo[0].isalnum() or termo[0] == "_") else ""
    termina_palavra = termo[-1].isalnum() or termo[-1] == "_"
    sufixo = "s?" if (aceitar_plural and termina_palavra and len(termo) > 1) else ""
    posfixo = r"(?!\w)" if termina_palavra else ""
    return re.search(rf"{prefixo}{re.escape(termo)}{sufixo}{posfixo}", texto) is not None


# Vocabulário de "é vaga remota" usado no campo local. Antes só tinha
# "remot" + "home office" — "Remote" (inglês) só passava por acidente, por
# conter a substring "remot", e faltava vocabulário que não compartilha
# essa raiz: "teletrabalho" (termo padrão em Portugal), "work from home",
# "anywhere". Centralizado aqui em vez de espalhado, e documentado que
# "remot" sozinho já cobre bastante coisa por ser raiz de palavra, não uma
# palavra fixa: Remoto, Remota, Remote, Trabalho Remoto, 100% Remoto,
# Fully Remote — todas contêm "remot" em algum ponto. "Remoto"/"remota"
# em espanhol usa a mesma raiz ("trabajo remoto"), então já cobertos.
#
# MEDIDO: faltava o vocabulário que NÃO compartilha a raiz "remot" em
# espanhol — "teletrabajo" é o termo padrão no mercado espanhol (visto ao
# vivo: "España (Teletrabajo)"), "trabajo a distancia" e "desde casa"
# também aparecem soltos, sem a raiz "remot" perto. Sem isso, vaga desses
# mercados ficava sem sinal orgânico de remoto (afeta a passada nacional
# de LinkedIn/LinkedIn Intl, que só tem esse texto como fallback quando
# não há filtro nativo — ver _e_remoto em scrapers/linkedin.py e
# linkedin_intl.py) — direto no alvo do perfil internacional (Espanha +
# América Latina).
TERMOS_REMOTO = [
    "remot",  # raiz: Remoto/Remota/Remote/Trabalho Remoto/100% Remoto/Fully Remote
    "home office",
    "work from home",
    "trabalhe de casa",  # variante em português vista ao vivo no Catho
    "teletrabalho",  # português (Portugal)
    "teletrabajo",  # espanhol — termo padrão no mercado espanhol
    "trabajo a distancia",  # espanhol
    "desde casa",  # espanhol ("trabajo desde casa")
    "anywhere",
]


def _e_remoto(texto: str) -> bool:
    return any(termo in texto for termo in TERMOS_REMOTO)


# Vocabulário que contradiz "remoto" (usado em título, local e detalhe da
# vaga do LinkedIn). Evita falso positivo em termos técnicos como "hybrid cloud",
# "hybrid vehicle", "hybrid electric", "hybrid simulation" via lookahead negativo.
_PADROES_HIBRIDO = [
    re.compile(
        r"(?<!\w)(?:hybrid|hibrid[oa]|hybride)"
        r"(?!\s+(?:cloud|vehicle|vehicles|electric|powertrain|system|systems|"
        r"network|networks|model|models|architecture|simulation|ray|beamforming|ai|ml))(?!\w)"
    ),
    re.compile(r"(?<!\w)(?:semi[\s-]?presencial|trabalho\s+hibrido|modelo\s+hibrido|regime\s+hibrido|home\s+office\s+parcial)(?!\w)"),
    re.compile(r"(?<!\w)\d+\s*(?:days?|dias?)\s*(?:a\s+week|per\s+week|por\s+semana|in[\s-]office|on[\s-]site|presencia(?:l|is))(?!\w)"),
    re.compile(r"(?<!\w)(?:on[\s-]?site|in[\s-]?office)\s+\d+\s*(?:days?|dias?)(?!\w)"),
]
_PADROES_PRESENCIAL = [
    re.compile(r"(?<!\w)(?:on[\s-]?site|onsite|presencial|presentiel|in[\s-]?office|100%\s*in\s+office)(?!\w)"),
]


def _modalidade_pelo_texto(texto: str, incluir_padroes_extensos: bool = False) -> str | None:
    """Devolve 'Híbrido' ou 'Presencial' quando o texto declara regime não-remoto.
    Por padrão analisa título/local; com incluir_padroes_extensos=True analisa
    também descrições completas (ex: página de detalhe do LinkedIn).
    """
    if not texto:
        return None
    texto_norm = _normalizar(texto)
    padroes_hib = _PADROES_HIBRIDO if incluir_padroes_extensos else _PADROES_HIBRIDO[:2]
    if any(p.search(texto_norm) for p in padroes_hib):
        return "Híbrido"
    if any(p.search(texto_norm) for p in _PADROES_PRESENCIAL):
        return "Presencial"
    return None


def _modalidade_pelo_titulo(titulo: str) -> str | None:
    """Alias mantido para compatibilidade: detecta Híbrido/Presencial no título."""
    return _modalidade_pelo_texto(titulo, incluir_padroes_extensos=False)


_FLAGS_REMOTO = ("remoto", "remota", "remote")


def _confirma_remoto(modalidade_norm: str, local_norm: str) -> bool:
    """A vaga e remota?

    Caminho principal: o campo `modalidade`, preenchido pelo scraper na
    extracao. E o caminho certo -- detectar uma vez, na fonte, em vez de
    reparsear texto a cada chamada de combina_com().

    MEDIDO: exigir SO o campo criava falso negativo em toda fonte que nao
    expoe modalidade no card. Confirmado em teste: local="Home Office" com
    modalidade="" era REJEITADA no perfil Brasil, e o mesmo vale pra
    "100% Remoto", "Trabalhe de casa" e "Teletrabajo" escritos no campo de
    local. Todo o vocabulario de TERMOS_REMOTO existe exatamente pra
    reconhecer isso e tinha ficado inalcancavel nesse caminho.

    Fallback so quando `modalidade` esta VAZIA (fonte nao informou) -- nunca
    sobrepoe uma modalidade que a fonte declarou. Vaga marcada "Hibrido"
    ou "Presencial" continua nao sendo remota, mesmo com a palavra
    "remoto" solta no texto do local.

    Le so `local`, nunca o titulo. Concatenar os dois foi o bug original
    desta base: vaga americana com "Hybrid Remote" no TITULO batia "remot"
    e passava como remota, com local="Bloomington, IN".
    """
    if modalidade_norm in ("remoto", "remota"):
        return True
    return not modalidade_norm and _e_remoto(local_norm)


# MEDIDO: "Remote — US only", "Remote — India", "Remote — Portugal" e
# "Remote — Brazil only" passavam TODOS igual no filtro, porque _e_remoto()
# só confirma que existe a raiz "remot" e para de ler ali — não olha o que
# vem depois. "Remoto" não é uma categoria única: cada uma dessas vagas só
# aceita candidato de um país/região específico, e sem separar isso o
# sistema notifica vaga que o candidato nunca conseguiria assumir. Mapa
# nome de mercado (normalizado, sem acento) -> nome canônico pra exibir/
# comparar. Não é exaustivo de propósito — cobre os países já relevantes
# pro projeto (LOCATIONS_INTL/DOMINIOS_INDEED_INTL) mais os mercados
# medidos ao vivo (US, Índia) e alguns comuns o bastante pra valer a pena.
_MERCADOS_REMOTO = {
    "us": "Estados Unidos",
    "usa": "Estados Unidos",
    "united states": "Estados Unidos",
    "estados unidos": "Estados Unidos",
    "eua": "Estados Unidos",
    "uk": "Reino Unido",
    "united kingdom": "Reino Unido",
    "reino unido": "Reino Unido",
    "india": "Índia",
    "brazil": "Brasil",
    "brasil": "Brasil",
    "portugal": "Portugal",
    "spain": "Espanha",
    "espanha": "Espanha",
    "espana": "Espanha",  # "España" já normalizado (sem ~) vira "espana"
    "mexico": "México",
    "colombia": "Colômbia",
    "argentina": "Argentina",
    "chile": "Chile",
    "canada": "Canadá",
    "germany": "Alemanha",
    "alemanha": "Alemanha",
    "france": "França",
    "frança": "França",
    "franca": "França",
    "netherlands": "Holanda",
    "holanda": "Holanda",
    "pays-bas": "Holanda",
    "switzerland": "Suíça",
    "suíça": "Suíça",
    "suica": "Suíça",
    "suisse": "Suíça",
    "ireland": "Irlanda",
    "irlanda": "Irlanda",
    "belgium": "Bélgica",
    "bélgica": "Bélgica",
    "belgica": "Bélgica",
    "belgique": "Bélgica",
    "sweden": "Suécia",
    "suécia": "Suécia",
    "suecia": "Suécia",
    "denmark": "Dinamarca",
    "dinamarca": "Dinamarca",
    "norway": "Noruega",
    "noruega": "Noruega",
    "finland": "Finlândia",
    "finlândia": "Finlândia",
    "finlandia": "Finlândia",
    "austria": "Áustria",
    "áustria": "Áustria",
    "australia": "Austrália",
    "austrália": "Austrália",
    "italy": "Itália",
    "itália": "Itália",
    "italia": "Itália",
    "latam": "LATAM",
    "latin america": "LATAM",
    "america latina": "LATAM",
    "europe": "Europa",
    "europa": "Europa",
    "european union": "Europa",
    "european economic": "Europa",
    "european economic area": "Europa",
    "eea": "Europa",
    "emea": "EMEA",
    # Resto dos países hispanofalantes/lusófonos que MERCADOS_REMOTO_ACEITOS_INTL
    # passou a aceitar — sem entrada aqui, "Remote - Peru"/"Remote - Uruguay"
    # cai no mesmo "mercado não mapeado" que qualquer país não aceito (ver
    # comentário em _mercado_correspondente), e nunca bateria contra a lista
    # aceita mesmo sendo um país que o projeto quer aceitar.
    "peru": "Peru",
    "uruguay": "Uruguai",
    "uruguai": "Uruguai",
    "paraguay": "Paraguai",
    "paraguai": "Paraguai",
    "bolivia": "Bolívia",
    "ecuador": "Equador",
    "equador": "Equador",
    "venezuela": "Venezuela",
    "costa rica": "Costa Rica",
    "panama": "Panamá",
    "guatemala": "Guatemala",
    "honduras": "Honduras",
    "el salvador": "El Salvador",
    "nicaragua": "Nicarágua",
    "dominican republic": "República Dominicana",
    "republica dominicana": "República Dominicana",
    "puerto rico": "Porto Rico",
    "porto rico": "Porto Rico",
    "cuba": "Cuba",
    "angola": "Angola",
    "mozambique": "Moçambique",
    "mocambique": "Moçambique",
    "cape verde": "Cabo Verde",
    "cabo verde": "Cabo Verde",
}

# MEDIDO: "Remoto (Porto Alegre, RS)" e "Remoto (Santiago do Cacém)"
# viravam Portugal/Chile — a chave "porto" batia via \bporto\b dentro de
# "porto alegre" (busca por substring/palavra do _mercado_correspondente),
# e "santiago" batia dentro de "santiago do cacem" pelo mesmo motivo.
# Nome de cidade curto e comum É um pedaço válido de outro nome de lugar
# bem mais vezes do que nome de país (nenhum país se chama só "porto" ou
# "santiago" por acaso, mas MUITA cidade brasileira/portuguesa começa
# assim). Por isso cidade não entra em _MERCADOS_REMOTO (busca por
# substring, adequada pra nome de país inteiro) — fica num dicionário
# separado, casado por IGUALDADE do candidato inteiro (ver
# extrair_escopo_remoto), não por substring. "Remoto (Porto Alegre, RS)"
# nem chega aqui: a sigla "RS" já resolve Brasil antes (ver
# _SIGLAS_UF_BRASIL). Isso só entra em jogo quando NÃO há sigla/país
# junto do nome — ex: "Remoto (Lisboa)" sozinho.
#
# Ainda existe ambiguidade entre PAÍSES diferentes pro mesmo nome de
# cidade (Valencia existe na Espanha E na Venezuela; Córdoba na Argentina
# E na Espanha; San José é capital da Costa Rica mas também cidade nos
# EUA) — sem base geográfica de verdade não dá pra resolver isso com
# certeza; a escolha abaixo é a leitura mais provável dado o escopo do
# projeto (mercado hispanofalante/lusófono), não uma garantia.
_CIDADES_MERCADO = {
    "lisboa": "Portugal",
    "lisbon": "Portugal",  # grafia inglesa, comum em card do LinkedIn
    "porto": "Portugal",
    "madrid": "Espanha",
    "barcelona": "Espanha",
    "valencia": "Espanha",
    "bilbao": "Espanha",
    # França & centros tech francófonos
    "paris": "França",
    "lyon": "França",
    "grenoble": "França",
    "toulouse": "França",
    "rennes": "França",
    "nantes": "França",
    "caen": "França",
    "sophia antipolis": "França",
    "meylan": "França",
    "marseille": "França",
    "nice": "França",
    "lille": "França",
    "bordeaux": "França",
    "strasbourg": "França",
    "gif-sur-yvette": "França",
    "saclay": "França",
    # Canadá
    "montreal": "Canadá",
    "toronto": "Canadá",
    "vancouver": "Canadá",
    "ottawa": "Canadá",
    "waterloo": "Canadá",
    "calgary": "Canadá",
    "quebec": "Canadá",
    # Alemanha
    "berlin": "Alemanha",
    "munich": "Alemanha",
    "munchen": "Alemanha",
    "frankfurt": "Alemanha",
    "stuttgart": "Alemanha",
    "hamburg": "Alemanha",
    # Reino Unido & Irlanda
    "london": "Reino Unido",
    "cambridge": "Reino Unido",
    "oxford": "Reino Unido",
    "bristol": "Reino Unido",
    "edinburgh": "Reino Unido",
    "manchester": "Reino Unido",
    "birmingham": "Reino Unido",
    "leeds": "Reino Unido",
    "glasgow": "Reino Unido",
    "belfast": "Reino Unido",
    "dublin": "Irlanda",
    # Outros polos europeus
    "amsterdam": "Holanda",
    "eindhoven": "Holanda",
    "rotterdam": "Holanda",
    "utrecht": "Holanda",
    "delft": "Holanda",
    "zurich": "Suíça",
    "geneva": "Suíça",
    "lausanne": "Suíça",
    "basel": "Suíça",
    "bern": "Suíça",
    "milan": "Itália",
    "milano": "Itália",
    "rome": "Itália",
    "turin": "Itália",
    "stockholm": "Suécia",
    "copenhagen": "Dinamarca",
    "helsinki": "Finlândia",
    "oslo": "Noruega",
    "brussels": "Bélgica",
    "vienna": "Áustria",
    # Comunidade autônoma/região espanhola — mesmo tratamento de cidade
    # (candidato inteiro igual à chave, sem risco de substring cruzado
    # com outro país, já que nenhuma colide).
    "catalunya": "Espanha",
    "cataluna": "Espanha",  # "Catalunya"/"Cataluña" sem acento
    "andalucia": "Espanha",
    "galicia": "Espanha",
    "pais vasco": "Espanha",
    "euskadi": "Espanha",
    "canarias": "Espanha",
    "sevilla": "Espanha",
    "malaga": "Espanha",
    "lugo": "Espanha",
    "vizcaya": "Espanha",
    "bizkaia": "Espanha",
    "guipuzcoa": "Espanha",
    "gipuzkoa": "Espanha",
    "leiria": "Portugal",
    # MEDIDO no jobradar.log: cidades de pais ACEITO que apareciam como
    # descarte por escopo, uma a uma, so por nao estarem aqui — "zaragoza",
    # "braga", "funchal", "elche", "ciudad real", "mendoza", "rosario",
    # "bucaramanga", "palma de mallorca". Somadas passam de 30 vagas nos
    # ciclos registrados. Custo de manter a lista maior e zero (so
    # comparacao de string); o custo de faltar um nome e falso negativo,
    # que e o erro caro aqui.
    #
    # Nome que tambem existe no Brasil (Braga/PB, Rosario/MA, Coimbra/MG)
    # nao vira risco: a sigla de UF resolve Brasil antes, no laco de
    # segmentos la em cima, e so chega aqui quando nao ha UF nenhuma junto.
    "braga": "Portugal",
    "coimbra": "Portugal",
    "aveiro": "Portugal",
    "funchal": "Portugal",
    "zaragoza": "Espanha",
    "elche": "Espanha",
    "ciudad real": "Espanha",
    "murcia": "Espanha",
    "alicante": "Espanha",
    "vigo": "Espanha",
    "palma de mallorca": "Espanha",
    "illes balears": "Espanha",
    "islas baleares": "Espanha",
    "mendoza": "Argentina",
    "rosario": "Argentina",
    "bucaramanga": "Colômbia",
    "cali": "Colômbia",
    "barranquilla": "Colômbia",
    "cartagena": "Colômbia",
    "valparaiso": "Chile",
    "arequipa": "Peru",
    "cidade do mexico": "México",
    "ciudad de mexico": "México",
    "guadalajara": "México",
    "monterrey": "México",
    "bogota": "Colômbia",
    "medellin": "Colômbia",
    "buenos aires": "Argentina",
    "cordoba": "Argentina",
    "santiago": "Chile",
    "lima": "Peru",
    "montevideu": "Uruguai",
    "montevideo": "Uruguai",
    "assuncao": "Paraguai",
    "asuncion": "Paraguai",
    "la paz": "Bolívia",
    "santa cruz de la sierra": "Bolívia",
    "quito": "Equador",
    "guayaquil": "Equador",
    "caracas": "Venezuela",
    "san jose": "Costa Rica",
    "cidade do panama": "Panamá",
    "panama city": "Panamá",
    "cidade da guatemala": "Guatemala",
    "guatemala city": "Guatemala",
    "tegucigalpa": "Honduras",
    "san salvador": "El Salvador",
    "managua": "Nicarágua",
    "santo domingo": "República Dominicana",
    "san juan": "Porto Rico",
    "havana": "Cuba",
    "havanna": "Cuba",
    "luanda": "Angola",
    "maputo": "Moçambique",
    "praia": "Cabo Verde",
}

# Termos que aparecem depois de "remote" mas NÃO restringem geografia —
# "Remote (Anywhere)"/"Remote - Worldwide" é remoto sem escopo nenhum,
# equivalente a não achar mercado nenhum (retorna "").
_MERCADOS_SEM_RESTRICAO = {"anywhere", "worldwide", "global"}

# Palavras de apoio que aparecem junto do nome do mercado mas não fazem
# parte dele — "US only", "Brazil based", "US timezone" — removidas antes de
# tentar casar contra _MERCADOS_REMOTO, senão "us only" nunca bateria com a
# chave "us".
_PALAVRAS_IGNORAR_ESCOPO = {
    "only", "based", "timezone", "timezones", "time", "zone", "zones",
    "somente", "apenas",
    # MEDIDO: "Greater Buenos Aires", "Medellín Metropolitan Area", "Porto
    # Metropolitan Area", "Madrid, Madrid provincia" — formato comum de
    # local do LinkedIn pra cidade da Ibéria/LATAM, mas "greater"/
    # "metropolitan"/"area"/"provincia" sobrando no meio impedia bater
    # contra _CIDADES_MERCADO (que exige igualdade do candidato inteiro).
    # NÃO é o mesmo risco do comentário abaixo sobre "Greater Seattle
    # Area" virar aceito sem querer: aqui a palavra só é REMOVIDA do
    # candidato antes de checar contra a lista fechada de cidades
    # aceitas — "seattle" continua não estando nela, então "Greater
    # Seattle Area" continua caindo em "não reconhecido" normalmente.
    "greater", "metropolitan", "metropolitana", "area", "provincia",
}

# Palavras em português que indicam descrição de ABRANGÊNCIA dentro do
# Brasil, não nome de país — ex: "Remoto (Barueri + 35 cidades)" (visto ao
# vivo em jobs.db). Sem essa lista, esse tipo de vaga nacional virava
# "escopo declarado mas não reconhecido" e era barrada pela mesma lógica
# que bloqueia país estrangeiro fora da lista aceita (ver
# extrair_escopo_remoto). Só cobre vocabulário em PORTUGUÊS de propósito —
# o equivalente em inglês ("area", "metropolitan", "county", "metro") é
# exatamente o sinal real de vaga americana sem sigla de estado explícita
# (ex: "Remote (Greater Seattle Area)", "Remote (Dallas-Fort Worth
# Metroplex)") e esse caso PRECISA continuar caindo em "não reconhecido" —
# tratá-lo como sem restrição reabriria o vazamento de vaga americana que
# esse fix inteiro existe pra fechar.
_PALAVRAS_REGIAO_BR = {"cidade", "cidades", "regiao", "distrito", "condado"}

# MEDIDO em producao (jobradar.log): 179 descartes com escopo "en" — o
# segundo maior motivo de descarte do projeto, atras so de "Estados
# Unidos" (que e descarte correto). Vem do formato do LinkedIn em
# espanhol, "Espana (En remoto)" e "En remoto": depois que
# _remover_ruido_escopo tira a raiz "remot", sobra a preposicao "en"
# sozinha como candidato a mercado. Preposicao solta nao e nome de lugar
# nenhum — e o mesmo caso de "remoto sem escopo declarado", que precisa
# devolver conjunto vazio (sem restricao), nao um escopo desconhecido que
# reprova a vaga. Atingia direto o alvo do perfil internacional (vaga
# remota na Espanha).
#
# Usado so pra decidir se o candidato INTEIRO e ruido — as palavras nao
# sao removidas do meio do texto, de proposito: "de"/"do"/"da" fazem
# parte de nome de lugar de verdade ("Cidade do Mexico", "Santiago do
# Cacem"), e remove-las quebraria o casamento com _CIDADES_MERCADO.
_PALAVRAS_SEM_GEOGRAFIA = {
    "en", "em", "in", "at", "de", "do", "da", "a", "o", "the",
    "y", "e", "and", "desde", "para", "no", "na",
}

# Separador entre a raiz "remot..." e o texto de escopo que vem depois:
# travessão/hífen ("Remote — US only", "Remote - India"), vírgula ("Remote,
# United States") ou parênteses ("Remote (Brazil only)"). Sem nenhum desses
# logo após "remot", não tem escopo textual pra ler (ex: "Remote" sozinho,
# ou "Remoto" sem complemento) — trata como sem restrição.
_PADRAO_ESCOPO_SEPARADOR = re.compile(r"remot[eoa]\w*\s*[–—\-,(:]+\s*")

# MEDIDO: quando quem confirma remoto é `modalidade` (não o separador —
# ver ramo `elif modalidade_norm in (...)` em extrair_escopo_remoto),
# `resto` vira o texto de `local` INTEIRO, sem cortar nada antes dele.
# Isso deixa vocabulário de modalidade (raiz "remot", "home office"...) e
# o placeholder "Não informado" (valor padrão de `local` em todo scraper
# que não achou o campo — Catho, Gupy, Indeed, LinkedIn, Solides, Trampos,
# WeWorkRemotely...) dentro do candidato a mercado. Nenhum dos dois é
# nome de país: local="Remoto" -> candidato "remoto"; local="Não
# informado" -> candidato "nao informado"; local="Não informado (Remoto)"
# -> candidato "nao informado (remoto)"; local="Home Office" -> candidato
# "home office" — todos caem no fallback de _mercados_correspondentes
# como "escopo desconhecido" e são BARRADOS por MERCADOS_REMOTO_ACEITOS,
# quando na verdade são vaga remota sem NENHUM escopo geográfico
# declarado (deveria ser conjunto vazio, sem restrição). 59 registros
# nesse formato sobreviviam no jobs.db só porque foram gravados quando
# `modalidade` ainda vinha vazia (o ramo modalidade nem existia). Remove
# os dois antes de montar `candidato` — ver _remover_ruido_escopo.
_PLACEHOLDER_LOCAL_AUSENTE = "nao informado"

_PADRAO_VOCABULARIO_MODALIDADE = re.compile(
    "|".join(
        r"remot\w*" if termo == "remot" else re.escape(termo)
        for termo in TERMOS_REMOTO
    )
)


def _remover_ruido_escopo(texto: str) -> str:
    """Tira vocabulário de modalidade e o placeholder de local ausente de
    um texto já normalizado (ver MEDIDO acima) — o que sobrar é candidato
    real a nome de mercado, não ruído de "isso é remoto" repetido ou "não
    sei o local"."""
    texto = _PADRAO_VOCABULARIO_MODALIDADE.sub(" ", texto)
    texto = texto.replace(_PLACEHOLDER_LOCAL_AUSENTE, " ")
    texto = texto.replace("(", " ").replace(")", " ")
    return re.sub(r"\s+", " ", texto).strip()

def _limpar_segmento(seg: str) -> str:
    """Mesma limpeza aplicada ao candidato inteiro (palavra de apoio fora,
    token sem letra fora), mas por SEGMENTO — e o que permite casar
    "Medellin Metropolitan Area" -> "medellin" e "4000 Porto" -> "porto"
    contra _CIDADES_MERCADO, que compara por igualdade."""
    palavras = [
        p for p in seg.split()
        if p not in _PALAVRAS_IGNORAR_ESCOPO and any(c.isalpha() for c in p)
    ]
    return " ".join(palavras).strip()

# MEDIDO em produção (jobs.db, fonte LinkedIn): 246 de 269 notificações
# (91%) vieram no formato "Remoto (Cidade, SIGLA)" — ex: "Remoto (New York,
# NY)", "Remoto (Austin, TX)", "Remoto (Seattle, WA)". Nenhuma batia em
# _MERCADOS_REMOTO porque esse dicionário só reconhece NOME DE PAÍS
# ("us"/"united states"/...), nunca sigla de estado — e o texto real do
# LinkedIn pra vaga remota americana quase nunca escreve "United States"
# por extenso, só a cidade-âncora + sigla de 2 letras do estado. Resultado:
# toda essa vaga passava como "remoto sem escopo declarado" (comportamento
# correto só quando de fato não há como saber o mercado) mesmo sendo
# claramente uma vaga americana — driblava MERCADOS_REMOTO_ACEITOS por
# completo. Lista das 50 siglas + DC.
_SIGLAS_ESTADOS_EUA = {
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "hi", "id",
    "il", "in", "ia", "ks", "ky", "la", "me", "md", "ma", "mi", "mn", "ms",
    "mo", "mt", "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok",
    "or", "pa", "ri", "sc", "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv",
    "wi", "wy", "dc",
}

# MEDIDO: "Remoto (Maceió, AL)", "Remoto (Belém, PA)", "Remoto (Florianópolis,
# SC)", "Remoto (Cuiabá, MT)", "Remoto (São Luís, MA)", "Remoto (Campo
# Grande, MS)" — as 27 UFs brasileiras usam sigla de 2 letras igual ao
# estado americano, e 6 delas colidem literalmente com uma sigla dos EUA
# (AL/Alabama, MA/Massachusetts, MT/Montana, MS/Mississippi, PA/Pennsylvania,
# SC/South Carolina). Sem desambiguar, toda vaga remota numa capital
# brasileira com sigla ambígua virava "Estados Unidos" e era barrada — o
# mesmo bug que motivou o fix de _SIGLAS_ESTADOS_EUA, só que na direção
# oposta.
#
# Todas as 27 siglas de UF, não só as ambíguas — cidade brasileira fora do
# Nordeste (Rio de Janeiro/RJ, São Paulo/SP...) também não tinha como bater
# em _MERCADOS_REMOTO nem na rede de segurança de CIDADES (que é só
# Nordeste, feita pra vaga presencial/híbrida, não pensada pra cobrir
# escopo de vaga remota do Brasil inteiro).
_SIGLAS_UF_BRASIL = {
    "ac", "al", "ap", "am", "ba", "ce", "df", "es", "go", "ma", "mt", "ms",
    "mg", "pa", "pb", "pr", "pe", "pi", "rj", "rn", "rs", "ro", "rr", "sc",
    "sp", "se", "to",
}

# As 6 siglas que colidem com estado americano — só nessas precisa olhar o
# nome da cidade antes de decidir Brasil vs EUA. Sigla de UF que não colide
# (RJ, SP, PE...) já resolve sozinha, nenhum estado americano usa essas.
_SIGLAS_UF_AMBIGUAS = {"al", "ma", "mt", "ms", "pa", "sc"}

# Capital de cada estado brasileiro (+DF), normalizado — usado só pra
# desambiguar as 6 siglas acima. Cobre exatamente o formato que o LinkedIn
# mostra pra vaga remota brasileira ("Remoto (Capital, UF)"), sem precisar
# de uma base de cidade completa.
_CAPITAIS_BRASIL = {
    "rio branco", "maceio", "macapa", "manaus", "salvador", "fortaleza",
    "brasilia", "vitoria", "goiania", "sao luis", "cuiaba", "campo grande",
    "belo horizonte", "belem", "joao pessoa", "curitiba", "recife",
    "teresina", "rio de janeiro", "natal", "porto alegre", "porto velho",
    "boa vista", "florianopolis", "sao paulo", "aracaju", "palmas",
}

# MEDIDO: "Monterrey, N.L.", "Cuauhtémoc, CDMX", "León, Gto.", "Ciudad
# Juárez, Chih.", "Guadalajara, Jal.", "San Luis Potosí, S.L.P." — mesmo
# formato "Cidade, SIGLA" do card americano/brasileiro, mas o LinkedIn
# nunca resolvia porque não existia sigla mexicana nenhuma cadastrada.
# Sem colisão com _SIGLAS_UF_BRASIL/_SIGLAS_ESTADOS_EUA (nenhuma bate
# igual), então checa direto, sem precisar de desambiguação por cidade
# como as 6 UFs brasileiras ambíguas. Ponto já foi removido de `texto_norm`
# antes de chegar aqui (ver extrair_escopo_remoto), então "n.l"/"s.l.p"
# chegam como "nl"/"slp".
_SIGLAS_ESTADOS_MEXICO = {
    "ags", "bc", "bcs", "cam", "chis", "chih", "coah", "col", "cdmx",
    "dgo", "gto", "gro", "hgo", "jal", "mex", "mich", "mor", "nay", "nl",
    "oax", "pue", "qro", "qroo", "slp", "sin", "son", "tab", "tamps",
    "tlax", "ver", "yuc", "zac",
}


def _mercados_correspondentes(candidato: str) -> set[str]:
    """Devolve TODOS os mercados que o candidato menciona, não só o
    primeiro.

    MEDIDO: "Remote - Brazil/LATAM" e "Remote - LATAM + Brazil" resolviam
    pra um único mercado ("Brasil"), porque a versão antiga (chamada
    _mercado_correspondente) parava no primeiro match — e a ordem de busca
    era por tamanho de chave ("brazil", 6 letras, antes de "latam", 5),
    não pela ordem em que os mercados aparecem no texto. Vaga aberta pra
    LATAM inteira (que o perfil internacional aceita) virava só "Brasil"
    (que ele rejeita de propósito), e a vaga se perdia mesmo sendo válida.
    Agora coleta todo mercado que aparece no texto — combina_com() aprova
    se qualquer um bater na lista aceita.
    """
    if not candidato or candidato in _MERCADOS_SEM_RESTRICAO:
        return set()
    encontrados = {
        nome for chave, nome in _MERCADOS_REMOTO.items()
        if re.search(rf"\b{re.escape(chave)}\b", candidato)
    }
    if encontrados:
        return encontrados
    # MEDIDO: filtro de mercado era blocklist disfarçada de allowlist —
    # país fora do dicionário (Vietnã, Nigéria, Polônia, Filipinas...)
    # devolvia conjunto vazio aqui, e conjunto vazio é tratado por
    # extrair_escopo_remoto/combina_com como "sem restrição declarada", ou
    # seja, PASSAVA pelo mesmo motivo que país aceito passava. Devolve o
    # candidato bruto num conjunto de 1 item em vez de vazio — não-vazio
    # sinaliza "escopo foi declarado no texto, só não está mapeado", o que
    # combina_com() agora trata como reprovado quando não bate a lista
    # aceita (ver RegrasFiltro.mercados_remoto_aceitos). Conjunto vazio
    # continua reservado só pra quando NÃO HÁ texto de escopo nenhum (ver
    # extrair_escopo_remoto) ou pra "Anywhere"/"Worldwide" explícito acima.
    return {candidato}


_PADROES_RESTRICAO_PAIS = [
    (
        re.compile(
            r"(?<!\w)(?:us|usa|united states)\s+only(?!\w)"
            r"|(?<!\w)only\s+(?:in|within|for|to)\s+(?:the\s+)?(?:us|usa|united states)(?!\w)"
            r"|(?<!\w)(?:us|usa|united states)[\s-]+(?:based|residents?|citizens?)\s+only(?!\w)"
            r"|(?<!\w)(?:us|usa|united states)\s+citizens?(?:\s+or\s+green\s+card)?(?!\w)"
            r"|(?<!\w)w-?2\s+only(?!\w)"
            r"|(?<!\w)(?:active\s+)?(?:secret|top\s+secret|security)\s+clearance(?!\w)"
            r"|(?<!\w)ts/sci(?!\w)"
        ),
        "US only / Restrito aos EUA",
    ),
    (
        re.compile(
            r"(?<!\w)(?:must|required to|need to|candidates must)\s+"
            r"(?:reside|be located|be based|live)\s+(?:in|within)\s+(?:the\s+)?"
            r"(?:us|usa|united states|uk|united kingdom|canada|eu|europe|european union|germany|france|australia)(?!\w)"
            r"|(?<!\w)(?:authorized|eligible)\s+to\s+work\s+in\s+(?:the\s+)?"
            r"(?:us|usa|united states|uk|united kingdom|canada|eu|european union)(?!\w)"
            r"|(?<!\w)(?:us|usa)\s+work\s+authorization\s+required(?!\w)"
        ),
        "Exige residência ou autorização local no exterior",
    ),
    (
        re.compile(
            r"(?<!\w)(?:uk|united kingdom|canada|eu|europe|european union|emea|australia|germany|france)\s+only(?!\w)"
        ),
        "Restrito a país/região estrangeira",
    ),
]

_PADROES_ABERTURA_BR_OU_GLOBAL = re.compile(
    r"(?<!\w)(?:brazil|brasil|latam|latin america|south america|worldwide|anywhere in the world|global remote|work from anywhere)(?!\w)"
)


def detectar_restricao_pais_exclusiva(texto: str, local_ou_escopos: str = "") -> str:
    """Detecta bloqueio geográfico exclusivo para o exterior (ex: 'US only',
    'must reside in the US', 'W2 only', 'security clearance', 'UK only').

    Retorna descrição curta da restrição quando encontrada e não houver
    abertura explícita para Brasil/LATAM; caso contrário retorna ''.
    """
    if not texto:
        return ""
    local_norm = _normalizar(local_ou_escopos).replace(".", "")
    if local_norm and any(
        k in local_norm for k in ("brazil", "brasil", "latam", "latin america", "south america", "worldwide", "anywhere")
    ):
        # Ainda assim, 'US only' explícito no próprio local ou título prevalece.
        pass

    texto_norm = _normalizar(texto).replace(".", "")
    for padrao, motivo in _PADROES_RESTRICAO_PAIS:
        if padrao.search(texto_norm):
            return motivo
    return ""


def extrair_escopo_remoto(texto_local: str, modalidade: str = "") -> set[str]:
    """Deriva o(s) mercado(s) geográfico(s) de uma vaga remota a partir do
    texto de `local`, quando a fonte expõe isso ali (ex: "Remote — US
    only", "Remote, Brazil", "Remote - LATAM + Brazil"). Retorna um
    CONJUNTO de nomes canônicos ({"Estados Unidos"}, {"Brasil", "LATAM"}...),
    um conjunto de 1 item com o texto bruto quando um escopo FOI declarado
    mas não bate em nenhum país conhecido (ex: "Remote - Vietnam" ->
    {"vietnam"} literal), ou conjunto VAZIO só quando não há NENHUM texto
    de escopo pra ler (remoto "puro", sem qualificador nenhum, ou
    "Anywhere"/"Worldwide" explícito).

    Conjunto vazio e "escopo desconhecido" são sinais DIFERENTES pra
    combina_com(): vazio é "sem restrição, aceita" (não tem base nenhuma
    pra rejeitar); qualquer conjunto não-vazio cuja INTERSEÇÃO com
    mercados_remoto_aceitos for vazia é rejeitado, mesmo quando os valores
    são país que o dicionário não reconhece — ver _mercados_correspondentes.

    MEDIDO: "Remote - Brazil/LATAM" e "Remote - LATAM + Brazil" (vaga
    aberta pra América Latina inteira) resolviam só pra "Brasil" quando a
    função devolvia um único valor — a vaga válida pro perfil
    internacional (que aceita LATAM) se perdia porque o valor sobrevivente
    era justamente o que ele rejeita de propósito. Devolver todos os
    mercados do texto, e aprovar se QUALQUER um bater na lista aceita
    (ver combina_com), resolve isso sem perder a precisão dos outros casos.

    MEDIDO: desde que modalidade virou campo próprio do Job (scraper não
    escreve mais "Remoto" dentro de `local`), toda essa extração ficava
    inalcançável pra fonte com filtro nativo — LinkedIn (f_WT=2) e
    WeWorkRemotely confirmam via `modalidade`, não mais via texto, então
    `local` chega aqui como só "New York, NY" ou "Bangalore, India", sem a
    raiz "remot" nenhuma. Sem o parâmetro `modalidade`, _PADRAO_ESCOPO_SEPARADOR
    nunca casava e a função devolvia conjunto vazio (sem restrição) pra
    QUALQUER vaga remota confirmada por campo — inclusive as americanas/
    indianas/etc que esse fix inteiro existe pra barrar. Quando não há
    separador no texto mas `modalidade` já diz remoto, trata `local`
    INTEIRO como candidato de escopo (a fonte confirmou modalidade por
    fora; o que sobra em `local` é só a âncora geográfica, sem precisar
    achar "remot" dentro dele). MEDIDO: tratar `local` inteiro sem limpar
    vocabulário de modalidade ("Remoto", "Home Office"...) nem o
    placeholder "Não informado" fazia esse vocabulário virar candidato a
    mercado — local="Remoto" resolvia pra {"remoto"}, desconhecido pra
    qualquer lista aceita, e a vaga era barrada mesmo sendo remota sem
    NENHUM escopo declarado. _remover_ruido_escopo tira os dois antes de
    montar o candidato.
    """
    texto_norm = _normalizar(texto_local)
    # MEDIDO: abreviação de estado com ponto ("N.L.", "S.L.P.", "Gto.",
    # "Chih.") sobrevivia ao _normalizar (que só mexe em caixa/acento) e
    # nunca batia contra sigla nenhuma (_SIGLAS_UF_MEXICO abaixo usa forma
    # sem ponto). Remove ponto do texto inteiro, cedo — mais simples que
    # tratar em cada abreviação/dicionário separadamente. "u.s" deixou de
    # ser alcançável em _MERCADOS_REMOTO por causa disso (a chave "us" já
    # cobre o mesmo caso), removida de lá.
    texto_norm = texto_norm.replace(".", "")
    modalidade_norm = _normalizar(modalidade)
    m = _PADRAO_ESCOPO_SEPARADOR.search(texto_norm)
    if m:
        resto = texto_norm[m.end():]
        resto = re.split(r"[)\n]", resto)[0]
    elif modalidade_norm in ("remoto", "remota"):
        resto = _remover_ruido_escopo(texto_norm)
        if not resto:
            return set()
    else:
        return set()

    # Formato "Cidade, SIGLA" (ex: "new york, ny") — a sigla de estado
    # depois da vírgula é o sinal de mercado aqui, não o nome da cidade
    # antes dela. Checa todo segmento separado por vírgula que NÃO seja o
    # primeiro (o primeiro é sempre a cidade nesse formato, nunca a sigla)
    # — ver comentário de _SIGLAS_ESTADOS_EUA acima.
    #
    # MEDIDO em produção (jobradar.log real, perfil Brasil): o card do
    # LinkedIn às vezes separa cidade e UF com hífen ("São Paulo - SP",
    # "Pelotas - RS", "Fortaleza - CE") em vez de vírgula — mesmo formato
    # "Cidade, SIGLA", separador diferente (confirmado ao vivo que o
    # próprio LinkedIn também usa vírgula em outros cards; os dois
    # formatos coexistem). Sem tratar hífen/travessão aqui, `resto` nunca
    # quebrava em segmentos (split(",") devolvia UM item só, o texto
    # inteiro com o hífen dentro) — a sigla nunca chegava a ser comparada
    # contra _SIGLAS_UF_BRASIL, e a vaga remota brasileira inteira virava
    # "escopo desconhecido" (candidato = "sao paulo - sp" literal) e era
    # descartada. Achado ao investigar pergunta direta da usuária sobre
    # cobertura de busca: um único ciclo do log real tinha 12 vagas
    # brasileiras (São Paulo, Pelotas, Campinas, Fortaleza, Salvador,
    # Campo Grande) descartadas só por esse motivo.
    segmentos = [s.strip(" .") for s in re.split(r"[,\-–—]", resto)]
    cidade = segmentos[0] if segmentos else ""
    for seg in segmentos[1:]:
        # UF brasileira primeiro: só as 6 ambíguas (colidem com sigla dos
        # EUA) precisam confirmar pela cidade — ver _SIGLAS_UF_AMBIGUAS.
        # UF que não colide (RJ, SP, PE...) já resolve sozinha.
        if seg in _SIGLAS_UF_BRASIL:
            if seg not in _SIGLAS_UF_AMBIGUAS or cidade in _CAPITAIS_BRASIL:
                return {"Brasil"}
        if seg in _SIGLAS_ESTADOS_EUA:
            return {"Estados Unidos"}
        # MEDIDO: "San Luis Potosi, S. L. P." chega como segmento "s l p"
        # (o ponto ja foi removido, o espaco nao) e nunca batia contra a
        # forma compacta "slp" do dicionario. Tirar o espaco cobre esse
        # formato sem afetar sigla que ja vem junta.
        if seg in _SIGLAS_ESTADOS_MEXICO or seg.replace(" ", "") in _SIGLAS_ESTADOS_MEXICO:
            return {"México"}

    # Nome de mercado por extenso também pode vir DEPOIS da cidade, não só
    # antes ("Florida, United States" — cortar no primeiro segmento, como
    # antes, jogava fora justamente o "United States" e devolvia "Florida",
    # que não bate em nenhuma chave de _MERCADOS_REMOTO). Substitui a
    # vírgula por espaço em vez de cortar, mantendo os segmentos na ordem
    # original — _mercados_correspondentes já faz busca por substring com
    # borda de palavra, então acha todo nome de mercado presente, em
    # qualquer posição.
    # MEDIDO: "08015, Barcelona, Barcelona provincia" — código postal
    # espanhol na frente vira palavra solta no candidato ("08015 barcelona
    # barcelona"), nunca bate em nenhuma chave. Puramente numérico nunca é
    # nome de mercado, então descarta direto.
    # MEDIDO: local="100% remoto" resolvia pro escopo {"100%"} — depois de
    # _remover_ruido_escopo tirar "remoto", sobrava "100%", que nao e digito
    # puro (tem "%") e por isso sobrevivia ao filtro antigo. Virava "escopo
    # declarado mas desconhecido" e REPROVAVA uma vaga remota sem restricao
    # geografica nenhuma. Exigir pelo menos uma letra cobre "100%", codigo
    # postal ("08015") e qualquer pontuacao solta de uma vez so.
    palavras = [
        p for p in resto.replace(",", " ").split()
        if p not in _PALAVRAS_IGNORAR_ESCOPO and any(c.isalpha() for c in p)
    ]

    # MEDIDO: formato espanhol "Cidade, Cidade provincia" (província tem o
    # mesmo nome da capital na maioria dos casos — "Madrid, Madrid
    # provincia", "Barcelona, Barcelona provincia") sobra como palavra
    # repetida depois de tirar "provincia" acima ("madrid madrid"), que
    # nunca bate IGUALDADE contra _CIDADES_MERCADO (que tem só "madrid").
    # Candidato com todas as palavras iguais colapsa pra uma só — não
    # afeta cidade composta de palavras DIFERENTES ("buenos aires",
    # "porto alegre"), só o caso degenerado de repetição.
    if len(set(palavras)) == 1:
        palavras = palavras[:1]

    candidato = " ".join(palavras).strip()

    if not candidato:
        return set()

    # "Barueri + 35 cidades" é abrangência DENTRO do Brasil, não nome de
    # país estrangeiro — ver _PALAVRAS_REGIAO_BR. Sai como conjunto vazio
    # (sem restrição) antes de chegar no fallback de "escopo desconhecido"
    # de _mercados_correspondentes, que rejeitaria isso pelo motivo errado.
    if any(p in _PALAVRAS_REGIAO_BR for p in candidato.split()):
        return set()

    # Cidade sozinha, sem sigla/país junto (ex: "Remoto (Porto Alegre)",
    # "Remoto (Lisboa)") — casamento por IGUALDADE do candidato inteiro,
    # não substring (ver comentário de _CIDADES_MERCADO acima pro motivo).
    # Capital brasileira primeiro: cobre "Porto Alegre"/"Porto Velho" sem
    # UF junto, que sem isso cairiam direto em _CIDADES_MERCADO e virariam
    # Portugal via "porto" — aqui o candidato já é a cidade inteira, então
    # não tem esse risco de substring.
    # Candidato feito SO de preposicao/artigo ("en", "em de") nao declara
    # geografia nenhuma — e remoto sem escopo, nao escopo desconhecido.
    # Ver _PALAVRAS_SEM_GEOGRAFIA (179 descartes reais com escopo "en").
    if all(p in _PALAVRAS_SEM_GEOGRAFIA for p in candidato.split()):
        return set()

    if candidato in _CAPITAIS_BRASIL:
        return {"Brasil"}
    if candidato in _CIDADES_MERCADO:
        return {_CIDADES_MERCADO[candidato]}

    # MEDIDO: o casamento acima exige que o candidato INTEIRO seja igual a
    # chave, entao qualquer formato "Cidade, Provincia" falhava mesmo com a
    # cidade conhecida. No log real: "mostoles madrid", "alcorcon madrid",
    # "itziar guipuzcoa", "campanillas malaga", "palma de mallorca illes
    # balears" — todas em pais que o projeto ACEITA, todas descartadas.
    # Casar SEGMENTO a segmento (cada pedaco separado por virgula/hifen,
    # limpo do mesmo ruido) resolve isso sem reabrir o falso positivo que
    # motivou o casamento por igualdade: continua sendo igualdade, so que
    # do segmento inteiro. "Porto Alegre" segue sendo o segmento inteiro
    # "porto alegre", que nao e igual a chave "porto" — nao vira Portugal.
    #
    # Capital brasileira antes de _CIDADES_MERCADO, mesma ordem e mesmo
    # motivo do bloco acima.
    for seg in (_limpar_segmento(x) for x in segmentos):
        if not seg:
            continue
        if seg in _CAPITAIS_BRASIL:
            return {"Brasil"}
        if seg in _CIDADES_MERCADO:
            return {_CIDADES_MERCADO[seg]}

    return _mercados_correspondentes(candidato)


# Padrões de data confirmados ao vivo neste projeto: "Publicada em 11/08"
# (Catho) e "Há 4 meses" / "Há 3 semanas" (LinkedIn, no card de busca).
# Regex sobre o TEXTO INTEIRO do card, em vez de um seletor CSS por site —
# cada fonte marca isso de um jeito diferente (às vezes nem tag própria,
# só texto solto), e adivinhar seletor sem inspecionar o DOM ao vivo é
# arriscado (podia quebrar silenciosamente ou pegar texto errado). Regex
# sobre o texto renderizado funciona em qualquer site sem esse risco — na
# pior hipótese não acha nada e publicado_em fica "" (aceitável, "quando
# existir").
_PADRAO_DATA_ABSOLUTA = re.compile(
    r"publicad[ao]\s+(?:em|há)?\s*:?\s*"
    r"(\d{1,2}\s+de\s+\w+(?:\s+de\s+\d{2,4})?|\d{1,2}/\d{1,2}(?:/\d{2,4})?)",
    re.IGNORECASE,
)
_PADRAO_DATA_RELATIVA = re.compile(
    # Plural como sufixo opcional (dias?/semanas?/anos?), não alternativa
    # separada — "dia|dias" bate "dia" primeiro e para aí, cortando o "s"
    # de "dias" (regex não escolhe o match mais longo, escolhe o primeiro).
    r"há\s+\d+\s+(?:dias?|semanas?|m[êe]s(?:es)?|anos?)",
    re.IGNORECASE,
)
_PADRAO_HOJE_ONTEM = re.compile(r"\b(hoje|ontem)\b", re.IGNORECASE)


def extrair_data_publicacao(texto_card: str) -> str:
    """Procura sinal de data de publicação no texto renderizado de um card
    de vaga. Cobre formato absoluto ("Publicada em 11/08", "Publicada em 11
    de agosto de 2026") e relativo ("Há 4 meses"). Retorna "" quando o site
    não expõe isso no card de busca — nem toda fonte tem.
    """
    for padrao in (_PADRAO_DATA_ABSOLUTA, _PADRAO_DATA_RELATIVA, _PADRAO_HOJE_ONTEM):
        m = padrao.search(texto_card)
        if m:
            return m.group(0).strip()
    return ""


# Ordem importa: do mais específico pro mais genérico.
_NIVEIS_SENIORIDADE = [
    ("Estágio/Trainee", (r"estagi[ao]", r"estagiari[ao]", r"estagio", r"trainee", r"intern(?:ship)?", r"apprentice", r"aprendiz")),
    ("Júnior", (r"junior", r"jr\.?", r"entry[\s-]?level", r"associate")),
    ("Pleno", (r"pleno", r"pl\.?", r"mid[\s-]?level", r"mid", r"intermediate")),
    ("Sênior", (r"senior", r"sr\.?", r"sênior")),
    ("Especialista", (r"especialista", r"specialist", r"staff", r"principal")),
    ("Liderança", (r"coordenador", r"coordenadora", r"gerente", r"manager", r"head", r"tech\s+lead", r"team\s+lead", r"lead", r"architect", r"arquiteto", r"director", r"diretor")),
]


def _detectar_senioridade(titulo: str) -> str:
    """Classifica o nível pelo título, sem excluir nada — a ideia é decidir
    na hora de ler a notificação se vale a pena abrir o link, não descartar
    vaga automaticamente (júnior pode virar sênior lendo a descrição, e
    "PL"/"Sr" no título nem sempre reflete o que a empresa pede de verdade).
    """
    titulo_norm = _normalizar(titulo)

    for nivel, padroes in _NIVEIS_SENIORIDADE:
        for padrao in padroes:
            if re.search(rf"(?<!\w){padrao}(?!\w)", titulo_norm):
                return nivel

    numeral = re.search(r"(?<!\w)(i{1,3}|iv)(?!\w)", titulo_norm)
    if numeral:
        return f"Nível {numeral.group(1).upper()}"

    return "Não especificado"


_PADROES_SALARIO = [
    re.compile(r"(?:Menos de|Mais de|Ate|Até|Up to)\s+(?:USD|EUR|GBP|CAD|BRL|R\$|\$|€|£)\s*\d+[\d.,]*(?:\s*(?:k|mil))?", re.IGNORECASE),
    re.compile(r"(?:USD|EUR|GBP|CAD|BRL|R\$|\$|€|£)\s*\d+[\d.,]*(?:\s*(?:k|mil))?(?:\s*(?:-|a|to|–)\s*(?:USD|EUR|GBP|CAD|BRL|R\$|\$|€|£)?\s*\d+[\d.,]*(?:\s*(?:k|mil))?)?(?:\s*(?:\/|\s*por\s*|\s*a\s*|\s*an\s*|\s*per\s*)(?:ano|mês|mes|hora|hr|dia|year|yr|month|mo|hour|h|day))?", re.IGNORECASE),
    re.compile(r"\b\d+[\d.,]*\s*(?:k|K)\s*(?:USD|EUR|GBP|CAD|BRL|reais|euros|dólares|dolares)?\s*(?:\/\s*(?:ano|year|yr|mês|mes|mo|dia|hora|h))?\b", re.IGNORECASE),
]


def extrair_salario(texto: str) -> str:
    """Extrai valor ou faixa salarial de um texto de vaga se mencionado."""
    for padrao in _PADROES_SALARIO:
        m = padrao.search(texto)
        if m:
            val = m.group(0).strip()
            if any(c.isdigit() for c in val):
                return val
    return ""


_PADROES_CONTRATO = [
    (re.compile(r"\b(?:presta[cç](?:ao|ão)\s+de\s+servi[cç]os?|prestador\s+de\s+servi[cç]os?)\b", re.IGNORECASE), "Prestação de Serviços"),
    (re.compile(r"\b(?:freelance|freelancer)\b", re.IGNORECASE), "Freelance"),
    (re.compile(r"\b(?:contractor|contract\s+basis|contract\s+to\s+hire|on\s+contract)\b", re.IGNORECASE), "Contractor"),
    (re.compile(r"\b(?:pj|pessoa\s+jur[ií]dica|b2b)\b", re.IGNORECASE), "PJ / B2B"),
    (re.compile(r"\b(?:clt|efetivo)\b", re.IGNORECASE), "CLT"),
    (re.compile(r"\b(?:part[\s-]time|meio\s+per[ií]odo)\b", re.IGNORECASE), "Part-time"),
    (re.compile(r"\b(?:full[\s-]time|tempo\s+integral)\b", re.IGNORECASE), "Full-time"),
    (re.compile(r"\b(?:est[aá]gio|internship|trainee)\b", re.IGNORECASE), "Estágio / Trainee"),
    (re.compile(r"\b(?:contract|contrato)\b", re.IGNORECASE), "Contrato"),
]


def extrair_tipo_contrato(texto: str) -> str:
    """Detecta menção explícita a tipo de contratação no texto."""
    for padrao, rotulo in _PADROES_CONTRATO:
        if padrao.search(texto):
            return rotulo
    return ""



@dataclass
class RegrasFiltro:
    """Agrupa as 6 regras que Job.combina_com() usa pra decidir se uma vaga
    bate ou não. Antes eram 6 parâmetros posicionais soltos, atravessando
    job.py -> utils/filtro.py -> main.py/main_intl.py — cada regra nova
    (já foram 6: forte, ambíguo, qualificador de dados, ferramenta,
    qualificador de cargo, cidade) alongava a lista de posições, e trocar a
    ordem de dois argumentos do mesmo tipo (duas list[str] quaisquer) não dá
    erro nenhum, só passa a filtrar errado em silêncio — nada no Python
    detecta isso, já que todos os parâmetros têm o mesmo tipo. Um objeto
    único com nome em cada campo elimina esse risco: a ordem da CHAMADA
    deixa de importar (kwargs/atributos nomeados), e esquecer um campo vira
    TypeError na hora (dataclass sem default nos campos obrigatórios), não
    filtro errado descoberto só depois.
    """
    keywords_forte: list[str]
    keywords_ambiguo: list[str]
    qualificadores_dados: list[str]
    ferramentas_titulo: list[str]
    qualificadores_cargo: list[str]
    cidades: list[str]
    # Mercados aceitos pra vaga remota COM escopo geográfico explícito no
    # texto (ver Job.escopo_remoto/extrair_escopo_remoto). None = não checa
    # escopo nenhum (aceita qualquer remoto, comportamento de antes desse
    # campo existir — default seguro pra quem ainda não configurou isso).
    # Lista vazia é diferente de None: significa "só aceita remoto SEM
    # escopo declarado", rejeitando todo mercado explícito.
    mercados_remoto_aceitos: list[str] | None = None
    # MEDIDO: perfil internacional não exigia espanhol/português na vaga em
    # si — só nos TERMOS de busca (ex: "data analyst spanish speaker"), que
    # nunca eram checados de novo depois. "Senior Data Analyst"/"Data
    # Analyst" remoto e sem mercado declarado passava sem nenhuma relação
    # com o idioma, porque o resultado bateu no termo de busca (que casa
    # contra o anúncio inteiro, não só o título que a gente guarda) sem que
    # "spanish"/"portuguese"/"latam" apareça em nada que sobra depois.
    #
    # Mesma lógica de keywords_ambiguo (cargo ambíguo só conta com
    # qualificador junto): quando o escopo já é um país que fala espanhol/
    # português (ver mercados_remoto_aceitos), o PAÍS é o próprio sinal de
    # idioma — não precisa achar a palavra no título também. Só entra em
    # jogo quando a vaga é remota SEM mercado declarado (escopo vazio, não
    # tem como saber o país), aí sim o título precisa mencionar idioma/
    # mercado hispanofalante-lusófono explicitamente. None = não checa
    # (BR não precisa — fonte já é 100% brasileira/portuguesa).
    idiomas_exigidos: list[str] | None = None
    palavras_exclusao: list[str] | None = None
    # Segmentação explícita de modalidades aceitas (ex: ["Remoto"] para
    # Internacional; ["Remoto", "Híbrido", "Presencial", ""] para Brasil).
    # None mantém compatibilidade legada (delegando para cidades).
    modalidades_aceitas: list[str] | None = None


@dataclass
class TemperaturaOferta:
    """Decomposição expressiva da temperatura da oferta (0 a 100)."""
    score: int
    nivel: str  # "Fervida", "Quente", "Morna", "Fria"
    emoji: str  # "🔥", "☀️", "🌤️", "🧊"
    tecnico: int  # 0-40
    modalidade: int  # 0-25
    comercial: int  # 0-20
    frescor: int  # 0-15
    etiqueta_modalidade: str

    @property
    def rotulo(self) -> str:
        return f"{self.emoji} {self.nivel.upper()} ({self.score}/100)"

    @property
    def resumo_eixos(self) -> str:
        return (
            f"Técnico {self.tecnico}/40 · Modalidade {self.modalidade}/25 · "
            f"Comercial {self.comercial}/20 · Frescor {self.frescor}/15"
        )


@dataclass
class _Avaliacao:
    """Resultado intermediário de Job._avaliar() — reaproveitado por
    combina_com() (filtro, decide passa/não passa) e pontuar_relevancia()
    (score, só ordena o que já passou). Extraído pra um lugar só depois de
    escopo_rejeitado_por_mercado ter precisado refazer parte da mesma conta
    separadamente (ver MEDIDO lá) — mais um método calculando a mesma coisa
    de outro jeito é exatamente o padrão que já causou bug real nesta base
    (ver extrair_escopo_remoto)."""
    aprovada: bool
    bate_forte: bool
    bate_ambiguo: bool
    bate_ferramenta: bool
    bate_remoto: bool
    escopos: set[str]
    mercado_confirmado: bool  # escopo bateu explicitamente um mercado aceito
    idioma_bateu_titulo: bool


# Calibração de senioridade alinhada ao perfil real (Pleno em Python/IA,
# Sistemas Embarcados e Telecom, PJ/CNPJ).
_NIVEIS_SENIORIDADE_ALVO = {"Pleno"}
_NIVEIS_SENIORIDADE_ACIMA_DO_ALVO = {"Sênior", "Especialista", "Liderança"}

_SITES_BICO = ("workana", "99freelas", "freelancer")
_SITES_REMOTO_NATIVO = (
    "workana", "99freelas", "freelancer", "we work remotely",
    "remotive", "jobicy", "himalayas", "remoteok",
)


def _tem_moeda_forte(salario: str) -> bool:
    if not salario:
        return False
    s = salario.upper()
    return any(tok in s for tok in ("USD", "EUR", "GBP", "CAD", "CHF", "US$", "$", "€", "£"))


def _pontos_frescor(publicado_em: str, antiga: bool) -> int:
    if antiga:
        return 0
    texto = _normalizar(publicado_em)
    if not texto:
        return 8  # neutro quando a fonte não informa data
    if any(t in texto for t in ("hoje", "ontem", "agora", "just", "new", "hora", "hour", "minuto", "minute", "0d", "1d")):
        return 15
    if "dia" in texto or "day" in texto:
        m = re.search(r"(\d+)\s*(?:dia|day)", texto)
        if m and int(m.group(1)) <= 3:
            return 13
        return 11
    if "semana" in texto or "week" in texto:
        return 7
    return 9


@dataclass
class Job:
    titulo: str
    empresa: str
    local: str
    link: str
    site: str
    publicado_em: str = ""
    modalidade: str = ""
    salario: str = ""
    tipo_contrato: str = ""
    escopo_indefinido: bool = False
    modalidade_verificada: bool = False
    categoria_oferta: str = ""  # "bico" | "permanente"
    porte_empresa: str = ""  # ex: "Startup", "Pequena/média empresa"
    senioridade_declarada: str = ""  # ex: "Pleno" quando o portal informa em badge separado
    restricao_geografica: str = ""  # ex: "US only / Restrito aos EUA"
    alcance_remoto_confirmado: str = ""  # ex: "Global" | "LATAM" | "Brasil" quando confirmado na descrição
    relevancia: int = 0
    motivo: str = ""

    def __post_init__(self):
        """Normaliza modalidade contra título/local, detecta contrato/salário e
        define categoria_oferta ('bico' vs 'permanente')."""
        modalidade_real = _modalidade_pelo_texto(f"{self.titulo} {self.local}", incluir_padroes_extensos=False)
        if modalidade_real and self.modalidade in ("Remoto", ""):
            self.modalidade = modalidade_real
            self.modalidade_verificada = True

        site_norm = _normalizar(self.site)
        if self.modalidade == "Remoto" and any(s in site_norm for s in _SITES_REMOTO_NATIVO):
            self.modalidade_verificada = True

        if not self.tipo_contrato:
            if any(s in site_norm for s in _SITES_BICO):
                self.tipo_contrato = "Prestação de Serviços / Freelance"
            else:
                contrato_detectado = extrair_tipo_contrato(f"{self.titulo} {self.local}")
                if contrato_detectado:
                    self.tipo_contrato = contrato_detectado

        if not self.salario:
            salario_detectado = extrair_salario(self.titulo)
            if salario_detectado:
                self.salario = salario_detectado

        if not self.restricao_geografica:
            self.restricao_geografica = detectar_restricao_pais_exclusiva(
                f"{self.titulo} {self.local}", self.local
            )

        if not self.categoria_oferta:
            self.categoria_oferta = "bico" if self.e_prestacao_servico else "permanente"

    def aplicar_verificacao_detalhe(self, texto_detalhe: str, workplace_badge: str = "") -> None:
        """Confirma ou corrige a modalidade usando o texto/badge da página de
        detalhe da vaga (ex: LinkedIn jobPosting), além de extrair salário,
        tipo de contrato e restrições geográficas (ex: 'US only') na descrição."""
        badge_norm = _normalizar(workplace_badge)
        modalidade_detalhe = None
        if badge_norm:
            if any(t in badge_norm for t in ("hybrid", "hibrid", "hybride")):
                modalidade_detalhe = "Híbrido"
            elif any(t in badge_norm for t in ("on-site", "onsite", "on site", "presencial", "presentiel")):
                modalidade_detalhe = "Presencial"
            elif any(t in badge_norm for t in ("remote", "remoto", "teletrav")):
                modalidade_detalhe = "Remoto"

        if not modalidade_detalhe and texto_detalhe:
            modalidade_detalhe = _modalidade_pelo_texto(texto_detalhe, incluir_padroes_extensos=True)

        if modalidade_detalhe in ("Híbrido", "Presencial"):
            self.modalidade = modalidade_detalhe
            self.modalidade_verificada = True
        elif self.modalidade == "Remoto" and (modalidade_detalhe == "Remoto" or texto_detalhe or badge_norm):
            self.modalidade_verificada = True

        if not self.tipo_contrato and texto_detalhe:
            contrato_detectado = extrair_tipo_contrato(texto_detalhe)
            if contrato_detectado:
                self.tipo_contrato = contrato_detectado

        if not self.salario and texto_detalhe:
            salario_detectado = extrair_salario(texto_detalhe)
            if salario_detectado:
                self.salario = salario_detectado

        if texto_detalhe:
            if not self.restricao_geografica:
                self.restricao_geografica = detectar_restricao_pais_exclusiva(texto_detalhe, self.local)
            if not self.restricao_geografica and not self.alcance_remoto_confirmado:
                det_norm = _normalizar(texto_detalhe)
                if _contem_termo("brasil", det_norm) or _contem_termo("brazil", det_norm):
                    self.alcance_remoto_confirmado = "Brasil"
                elif _contem_termo("latam", det_norm) or _contem_termo("latin america", det_norm):
                    self.alcance_remoto_confirmado = "LATAM"
                elif _PADROES_ABERTURA_BR_OU_GLOBAL.search(det_norm):
                    self.alcance_remoto_confirmado = "Global"

        if self.e_prestacao_servico:
            self.categoria_oferta = "bico"

    @property
    def e_prestacao_servico(self) -> bool:
        """True se for prestação de serviço, contractor, freelance, PJ, B2B ou projeto."""
        site_norm = _normalizar(self.site)
        if any(s in site_norm for s in _SITES_BICO):
            return True
        texto = f"{self.tipo_contrato} {self.titulo}".lower()
        texto_norm = _normalizar(texto)
        termos = [
            "contractor", "contract", "contrato", "prestacao de servico",
            "prestador", "freelance", "freelancer", "pj", "b2b",
            "projeto", "project", "hourly", "fixed price", "fixed-price",
            "short term", "short-term", "consultor", "consultant",
        ]
        return any(_contem_termo(t, texto_norm) for t in termos)

    @property
    def id(self) -> str:
        """Identificador único da vaga, baseado no link (evita duplicatas).

        O hash usa o link sem query string (?utm_source=..., ?jobBoardSource=...
        etc.), porque alguns sites variam esses parâmetros entre visitas à
        mesma vaga — se entrassem no hash, a mesma vaga poderia gerar IDs
        diferentes em runs distintos e disparar notificação duplicada.
        """
        partes = urlsplit(self.link)
        link_normalizado = urlunsplit((partes.scheme, partes.netloc, partes.path, "", ""))
        return hashlib.md5(link_normalizado.encode()).hexdigest()

    @property
    def chave_secundaria(self) -> str:
        """Chave de dedup secundária: empresa + título normalizados.

        O `.id` sozinho é hash da URL — a mesma vaga publicada em fontes
        diferentes (ex: Gupy e LinkedIn, ou LinkedIn BR e LinkedIn Intl) tem
        URL diferente em cada uma, então o `.id` também diverge e a vaga
        passa como "nova" mais de uma vez. Medido: 23% de repetição (60
        registros pra 46 pares distintos). Empresa+título normalizados
        (minúsculo, sem acento) captura isso mesmo com pequena variação de
        formatação entre sites.
        """
        return f"{_normalizar(self.empresa)}|{_normalizar(self.titulo)}"

    @property
    def eh_startup(self) -> bool:
        """True quando a vaga ou portal sinaliza ambiente de startup."""
        texto = _normalizar(f"{self.porte_empresa} {self.empresa} {self.titulo}")
        return _contem_termo("startup", texto, aceitar_plural=True)

    @property
    def senioridade(self) -> str:
        """Nível classificado pelo badge do portal ou a partir do título.

        Isso é só informativo pra notificação — a vaga não é excluída por
        senioridade em nenhum momento do filtro.
        """
        if self.senioridade_declarada:
            return self.senioridade_declarada
        return _detectar_senioridade(self.titulo)

    @property
    def publicacao_antiga(self) -> bool:
        """True quando publicado_em bate um formato relativo em MESES ou
        ANOS (nunca dias/semanas) — ver _PADRAO_DATA_RELATIVA.

        MEDIDO: vaga real capturada no jobs.db (Solides, "ANALISTA DE
        DADOS / MIGRAÇÃO - PLENO") com publicado_em = "há 7 meses" —
        confirmado ao vivo que o Sólides ordena por "Data de postagem"
        (página 1 de "analista de dados" mostrando "há 1 dia" até "há 5
        dias" em sequência), então um resultado de meses só sobe pra
        página visível quando o TERMO de busca tem pouco volume — poucas
        vagas novas concorrendo, a antiga nunca é empurrada pra baixo.
        Mês inteiro sem a vaga sumir (nem o site atualizar a data) é sinal
        forte de vaga estagnada — pode já estar preenchida, ou a empresa
        esqueceu de tirar o anúncio do ar.

        Escopo deliberadamente limitado ao formato RELATIVO: "" (fonte não
        expõe data) e formato ABSOLUTO sem ano (ex: "Publicada em 11/08",
        ver _PADRAO_DATA_ABSOLUTA) sempre voltam False — não dá pra
        calcular idade de uma data absoluta sem saber o ano, então não
        arrisca falso positivo/negativo adivinhando. dia(s)/semana(s)
        também sempre False — só sinal INEQUÍVOCO de "há muito tempo"
        conta, não estimativa por ausência de dado.
        """
        texto = _normalizar(self.publicado_em)
        return "mes" in texto or "ano" in texto

    @property
    def escopo_remoto(self) -> set[str]:
        """Mercado(s) geográfico(s) da vaga remota ({"Estados Unidos"},
        {"Brasil", "LATAM"}...), derivado do texto de `local` — ver
        extrair_escopo_remoto(). Conjunto VAZIO quando o texto não declara
        restrição nenhuma (remoto "puro", ou vaga que nem é remota). Um
        texto pode declarar mais de um mercado ao mesmo tempo ("Remote -
        LATAM + Brazil") — devolve todos, não só o primeiro que bater. Só
        informativo por si só; combina_com() é quem decide se rejeita com
        base em RegrasFiltro.mercados_remoto_aceitos.

        `escopo_indefinido=True` (ver campo acima) força conjunto vazio
        direto, sem nem chamar extrair_escopo_remoto — usado quando
        `local` não representa mercado de contratação (ex: sede da empresa
        no WeWorkRemotely), então não tem base nenhuma pra derivar escopo
        dali, mesmo com modalidade="Remoto".

        Passa `self.modalidade` junto: fonte com filtro nativo (LinkedIn
        f_WT=2) confirma remoto por esse campo, não mais escrevendo
        "Remoto" dentro de `local` — sem isso, extrair_escopo_remoto nunca
        achava o separador "remot..." no texto e devolvia conjunto vazio
        (sem restrição) pra vaga remota confirmada, mesmo vinda dos
        EUA/Índia/etc.
        """
        if self.escopo_indefinido:
            return set()
        return extrair_escopo_remoto(self.local, self.modalidade)

    def combina_com(self, regras: RegrasFiltro) -> bool:
        """Verifica se a vaga bate com pelo menos uma keyword E uma cidade/modalidade.

        Cargo e localização são checados em campos separados (título e local,
        respectivamente) — antes eram concatenados num texto só, o que causava
        falso positivo: vaga americana com "Hybrid Remote" no TÍTULO batia
        com "remot" e passava como se fosse remota no Brasil, mesmo com
        local="Bloomington, IN". Cada critério agora só pode bater no campo
        que realmente representa.

        Título e local também são normalizados (minúsculo, sem acento) antes
        de comparar, assim como as keywords/cidades — evita falha de match
        por site escrever "Maceio" sem acento, ou por qualquer inconsistência
        de acentuação entre o texto do site e o que está no config.py.

        Cargo tem duas regras diferentes:
        - keywords_forte: só existe mesmo em vaga de dados/BI, basta bater no
          título.
        - keywords_ambiguo: também é usado em vaga de outra área (ex:
          "Business Analyst" existe em RH, finanças etc.) — só conta se o
          título TAMBÉM tiver um dos qualificadores (ex: "dados", "sql",
          "power bi"). É o que permite ir adicionando cargo adjacente
          (Product Analyst, CRM Analyst, Marketing Analyst) sem cada um virar
          fonte de ruído sozinho.
        """
        return self._avaliar(regras).aprovada

    def _avaliar(self, regras: RegrasFiltro) -> _Avaliacao:
        """Faz a conta completa uma vez só — combina_com() e
        pontuar_relevancia() leem o mesmo resultado, em vez de cada um
        recalcular por conta própria (ver MEDIDO em _Avaliacao)."""
        titulo_norm = _normalizar(self.titulo)
        local_norm = _normalizar(self.local)
        modalidade_norm = _normalizar(self.modalidade)

        # Se houver restrição geográfica exclusiva (ex: "US only", "W2 only",
        # "must reside in US") e a vaga não confirmar Brasil/LATAM, barra na hora.
        if self.restricao_geografica and regras.mercados_remoto_aceitos is not None:
            escopos_loc = self.escopo_remoto
            if not (escopos_loc & {"Brasil", "LATAM"}):
                return _Avaliacao(
                    aprovada=False,
                    bate_forte=False,
                    bate_ambiguo=False,
                    bate_ferramenta=False,
                    bate_remoto=False,
                    escopos=escopos_loc,
                    mercado_confirmado=False,
                    idioma_bateu_titulo=False,
                )

        # Se contiver qualquer palavra de exclusão no título (ex: suporte, vendas, comercial), rejeita na hora
        if regras.palavras_exclusao and any(
            _contem_termo(_normalizar(p), titulo_norm) for p in regras.palavras_exclusao
        ):
            return _Avaliacao(
                aprovada=False,
                bate_forte=False,
                bate_ambiguo=False,
                bate_ferramenta=False,
                bate_remoto=False,
                escopos=set(),
                mercado_confirmado=False,
                idioma_bateu_titulo=False,
            )

        bate_forte = any(
            _contem_termo(_normalizar(k), titulo_norm) for k in regras.keywords_forte
        )

        bate_ambiguo = any(
            _contem_termo(_normalizar(k), titulo_norm, aceitar_plural=True)
            for k in regras.keywords_ambiguo
        ) and any(
            _contem_termo(_normalizar(q), titulo_norm, aceitar_plural=True)
            for q in regras.qualificadores_dados
        )

        # Espelho da regra acima: ferramenta no título só vale com cargo junto.
        bate_ferramenta = any(
            _contem_termo(_normalizar(f), titulo_norm) for f in regras.ferramentas_titulo
        ) and any(
            _contem_termo(_normalizar(q), titulo_norm, aceitar_plural=True)
            for q in regras.qualificadores_cargo
        )

        bate_keyword = bate_forte or bate_ambiguo or bate_ferramenta

        quer_remoto = any(_normalizar(c) in _FLAGS_REMOTO for c in regras.cidades)
        bate_remoto = quer_remoto and _confirma_remoto(modalidade_norm, local_norm)

        escopos = self.escopo_remoto if bate_remoto else set()

        if bate_remoto and regras.mercados_remoto_aceitos is not None:
            if escopos:
                mercados_aceitos_norm = {_normalizar(m) for m in regras.mercados_remoto_aceitos}
                escopos_norm = {_normalizar(e) for e in escopos}
                if not (escopos_norm & mercados_aceitos_norm):
                    bate_remoto = False

        idioma_bateu_titulo = regras.idiomas_exigidos is not None and any(
            _contem_termo(_normalizar(i), titulo_norm) for i in regras.idiomas_exigidos
        )

        if bate_remoto and regras.idiomas_exigidos is not None and not escopos:
            if not idioma_bateu_titulo:
                bate_remoto = False

        bate_cidade = bate_remoto or any(
            _contem_termo(_normalizar(c), local_norm)
            for c in regras.cidades
            if _normalizar(c) not in _FLAGS_REMOTO
        )

        # Segmentação explícita de modalidade por perfil: se modalidades_aceitas
        # estiver definida, impede que modalidade não aceita (ex: Híbrido no
        # Internacional) passe por match acidental em cidades.
        modalidade_aceita = True
        if regras.modalidades_aceitas is not None:
            aceitas_norm = {_normalizar(m) for m in regras.modalidades_aceitas}
            if _confirma_remoto(modalidade_norm, local_norm):
                modalidade_efetiva = "remoto"
            else:
                modalidade_efetiva = modalidade_norm
            modalidade_aceita = modalidade_efetiva in aceitas_norm

        return _Avaliacao(
            aprovada=bate_keyword and bate_cidade and modalidade_aceita,
            bate_forte=bate_forte,
            bate_ambiguo=bate_ambiguo,
            bate_ferramenta=bate_ferramenta,
            bate_remoto=bate_remoto,
            escopos=escopos,
            mercado_confirmado=bate_remoto and bool(escopos),
            idioma_bateu_titulo=idioma_bateu_titulo,
        )

    @property
    def rotulo_alcance_remoto(self) -> str:
        """Indica claramente o alcance geográfico de vagas remotas para o Telegram."""
        escopos = self.escopo_remoto
        if "Brasil" in escopos or self.alcance_remoto_confirmado == "Brasil":
            return "🇧🇷 Brasil"
        if "LATAM" in escopos or self.alcance_remoto_confirmado == "LATAM":
            return "🌎 LATAM"
        if self.alcance_remoto_confirmado == "Global" or (escopos & {"Worldwide", "Global", "Anywhere"}):
            return "🌍 Global/Aberto"
        if escopos:
            paises = ", ".join(sorted(escopos))
            return f"🌐 {paises} (confirmar PJ/BR)"
        if _normalizar(self.local) in ("worldwide", "anywhere", "global", "remote", "remoto", "nao informado"):
            return "🌍 Aberto (sem restrição declarada)"
        return ""

    def _etiqueta_modalidade(self, av: _Avaliacao) -> str:
        modalidade_norm = _normalizar(self.modalidade)
        if av.bate_remoto or modalidade_norm in ("remoto", "remota"):
            base = "100% Remoto (Confirmado)" if self.modalidade_verificada else "Remoto (Não verificado)"
            alcance = self.rotulo_alcance_remoto
            return f"{base} · {alcance}" if alcance else base
        if modalidade_norm in ("hibrido", "hibrida"):
            return "Híbrido"
        if modalidade_norm == "presencial":
            return "Presencial"
        return "Modalidade não informada"

    def calcular_temperatura(self, regras: RegrasFiltro) -> TemperaturaOferta:
        """Calcula o termômetro multidimensional da oferta (0 a 100):
        - Técnico (0–40): aderência de cargo, ferramenta no título e senioridade
        - Modalidade & Escopo (0–25): 100% Remoto Verificado > Remoto > Híbrido > Presencial
        - Comercial & Bico (0–20): remuneração/moeda forte, prestação de serviços, idioma
        - Frescor (0–15): quão recente é a publicação (vaga antiga limitada a Morna)
        """
        av = self._avaliar(regras)

        if av.bate_forte:
            pts_cargo = 25
        elif av.bate_ambiguo:
            pts_cargo = 18
        else:
            pts_cargo = 10
        pts_ferramenta = 8 if av.bate_ferramenta else 0

        nivel = self.senioridade
        if nivel == "Pleno":
            pts_senioridade = 7
        elif nivel == "Não especificado" or nivel.startswith("Nível "):
            pts_senioridade = 5
        elif nivel == "Júnior":
            pts_senioridade = 4
        elif nivel == "Sênior":
            pts_senioridade = 2
        else:
            pts_senioridade = 0
        tecnico = min(40, pts_cargo + pts_ferramenta + pts_senioridade)

        modalidade_norm = _normalizar(self.modalidade)
        if av.bate_remoto:
            if self.modalidade_verificada and av.mercado_confirmado:
                pts_mod = 25
            elif self.modalidade_verificada:
                pts_mod = 22
            elif av.mercado_confirmado:
                pts_mod = 18
            else:
                pts_mod = 15
        elif modalidade_norm in ("hibrido", "hibrida"):
            pts_mod = 12
        elif modalidade_norm == "presencial":
            pts_mod = 8
        else:
            pts_mod = 10

        pts_comercial = 0
        if self.salario and self.salario.strip():
            pts_comercial += 12 if _tem_moeda_forte(self.salario) else 10
        if self.e_prestacao_servico:
            pts_comercial += 8
        if av.idioma_bateu_titulo:
            pts_comercial += 2
        comercial = min(20, pts_comercial)

        frescor = _pontos_frescor(self.publicado_em, self.publicacao_antiga)

        score = min(100, tecnico + pts_mod + comercial + frescor)
        if self.publicacao_antiga:
            score = min(score, 67)

        if score >= 85:
            nivel_temp, emoji = "Fervida", "🔥"
        elif score >= 68:
            nivel_temp, emoji = "Quente", "☀️"
        elif score >= 45:
            nivel_temp, emoji = "Morna", "🌤️"
        else:
            nivel_temp, emoji = "Fria", "🧊"

        return TemperaturaOferta(
            score=score,
            nivel=nivel_temp,
            emoji=emoji,
            tecnico=tecnico,
            modalidade=pts_mod,
            comercial=comercial,
            frescor=frescor,
            etiqueta_modalidade=self._etiqueta_modalidade(av),
        )

    def pontuar_relevancia(self, regras: RegrasFiltro) -> int:
        """Retorna a temperatura total da oferta (0 a 100)."""
        return self.calcular_temperatura(regras).score

    def motivo_aprovacao(self, regras: RegrasFiltro) -> str:
        """Resumo dos sinais que aprovaram a vaga."""
        av = self._avaliar(regras)
        if av.bate_forte:
            motivo = "Cargo forte"
        elif av.bate_ambiguo:
            motivo = "Cargo ambíguo + qualificador"
        else:
            motivo = "Ferramenta + cargo"
        if self.categoria_oferta == "bico":
            motivo += " · Bico/Projeto"
        if self.eh_startup:
            motivo += " · Startup"
        if self.salario and self.salario.strip():
            motivo += " · Remuneração informada"
        return motivo

    def escopo_rejeitado_por_mercado(self, regras: RegrasFiltro) -> set[str] | None:
        """Só pra diagnóstico/log (ver utils/filtro.py) — refaz o mesmo
        cálculo do gate de mercado que combina_com() usa, sem decidir nada
        sozinho (não influencia se a vaga passa ou não). Devolve o conjunto
        de escopos declarados quando ELE é o motivo da vaga não bater
        (remota, mercado declarado no texto, nenhum mercado declarado está
        na lista aceita) — None quando não se aplica: não é remota, não
        declarou mercado nenhum, ou o mercado bateu.

        MEDIDO: sem visibilidade de QUAL escopo derrubou a vaga, um país
        mal reconhecido (texto cru tipo "lagos nigeria", não mapeado em
        _MERCADOS_REMOTO) só aparece pro funil como "menos uma filtrada" —
        indistinguível de qualquer outro descarte. Foi assim que o bug do
        item 01 (escopo virando allowlist) passou despercebido até virar
        relato explícito.
        """
        if regras.mercados_remoto_aceitos is None:
            return None
        modalidade_norm = _normalizar(self.modalidade)
        quer_remoto = any(_normalizar(c) in _FLAGS_REMOTO for c in regras.cidades)
        if not (quer_remoto and _confirma_remoto(modalidade_norm, _normalizar(self.local))):
            return None
        escopos = self.escopo_remoto
        if not escopos:
            return None
        mercados_aceitos_norm = {_normalizar(m) for m in regras.mercados_remoto_aceitos}
        escopos_norm = {_normalizar(e) for e in escopos}
        if escopos_norm & mercados_aceitos_norm:
            return None
        return escopos
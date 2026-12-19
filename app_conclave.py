import time, random
import os
import re
import hmac
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

import streamlit as st
from google import genai
from google.genai import types
from openai import OpenAI

st.set_page_config(page_title="Conclave IA", page_icon="⚖️", layout="centered")


# --- Contador aproximado de tokens (foco na cota gratuita mais restrita) ---
LIMITE_DIARIO_GRATIS = 100000  # Ajuste conforme o menor limite gratuito (Groq/Gemini)

def estimar_tokens(texto: str) -> int:
    if not texto:
        return 0
    return max(1, round(len(texto) / 4))

def inicializar_contador_tokens():
    if "tokens_estimados_sessao" not in st.session_state:
        st.session_state["tokens_estimados_sessao"] = 0

def registrar_tokens(entrada: str, saida: str):
    inicializar_contador_tokens()
    st.session_state["tokens_estimados_sessao"] += estimar_tokens(entrada) + estimar_tokens(saida)

def exibir_contador_tokens():
    inicializar_contador_tokens()
    usado = st.session_state["tokens_estimados_sessao"]
    restante = max(0, LIMITE_DIARIO_GRATIS - usado)
    pct = min(1.0, usado / LIMITE_DIARIO_GRATIS) if LIMITE_DIARIO_GRATIS else 0.0
    st.caption(
        f"Tokens estimados (aprox.): **{usado:,}** / {LIMITE_DIARIO_GRATIS:,} "
        f"(restam ~**{restante:,}** na cota diária de referência)"
    )
    st.progress(pct)
    if pct >= 0.8:
        st.warning("Atenção: consumo estimado acima de 80% do limite gratuito configurado.")


import base64
from pathlib import Path as _Path

def aplicar_layout_tribunal():
    img_path = _Path("assets/conclave_bg.jpg")
    if img_path.exists():
        b64 = base64.b64encode(img_path.read_bytes()).decode()
        st.markdown(f"""
        <style>
        .stApp {{
            background-image: linear-gradient(rgba(15, 18, 25, 0.78), rgba(15, 18, 25, 0.88)),
                              url("data:image/jpeg;base64,{b64}");
            background-size: cover;
            background-position: center;
            background-attachment: fixed;
        }}
        </style>
        """, unsafe_allow_html=True)

aplicar_layout_tribunal()


def segredo(nome, padrao=""):
    try:
        return st.secrets[nome]
    except Exception:
        return os.getenv(nome, padrao)


MODELO_GEMINI = segredo("MODELO_GEMINI", "gemini-4-hydrogen")
MODELO_CETICO = segredo("MODELO_CETICO", "openai/gpt-oss-120b")
MODELO_PRAGMATICO = segredo("MODELO_PRAGMATICO", "qwen/qwen3.8-27b")

SENHA = segredo("APP_PASSWORD")
if SENHA and not st.session_state.get("ok"):
    st.title("⚖️ Conclave IA")
    s = st.text_input("Senha de acesso", type="password")
    if st.button("Entrar", use_container_width=True):
        if hmac.compare_digest(s.encode(), SENHA.encode()):
            st.session_state.ok = True
            st.rerun()
        else:
            st.error("Senha incorreta.")
    st.stop()

gemini = genai.Client(api_key=segredo("GEMINI_API_KEY"))
groq = OpenAI(api_key=segredo("GROQ_API_KEY"), base_url="https://api.groq.com/openai/v1")


# Modelos Gemini por ordem de preferência (o 2.º serve de fallback quando o 1.º dá 503)
MODELOS_GEMINI = [MODELO_GEMINI, "gemini-2.5-flash-lite"]


def _transitorio(e):
    msg = str(e)
    return any(k in msg for k in ("503", "UNAVAILABLE", "429", "overloaded", "rate_limit", "RESOURCE_EXHAUSTED"))


def chamar_gemini(prompt, sistema, busca=False):
    def _gerar(com_busca, modelo):
        cfg = types.GenerateContentConfig(
            system_instruction=sistema,
            tools=[types.Tool(google_search=types.GoogleSearch())] if com_busca else None,
        )
        return gemini.models.generate_content(model=modelo, contents=prompt, config=cfg).text

    def _com_retry(com_busca):
        ultimo = None
        for modelo in dict.fromkeys(MODELOS_GEMINI):
            for i in range(2):
                try:
                    return _gerar(com_busca, modelo)
                except Exception as e:
                    ultimo = e
                    if not _transitorio(e):
                        raise
                    time.sleep(1.5 * (i + 1) + random.random())
        raise ultimo

    if busca:
        try:
            return _com_retry(True)
        except Exception:
            return "(busca indisponível, resposta sem checagem externa)\n\n" + _com_retry(False)
    return _com_retry(False)


def chamar_groq(modelo, prompt, sistema, max_tokens=600):
    ultimo = None
    for i in range(3):
        try:
            r = groq.chat.completions.create(
                model=modelo,
                messages=[{"role": "system", "content": sistema}, {"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=max_tokens,
            )
            return r.choices[0].message.content
        except Exception as e:
            ultimo = e
            if "429" not in str(e) and "rate_limit" not in str(e):
                raise
            try:
                espera = float(e.response.headers.get("retry-after"))
            except Exception:
                espera = 15 * (i + 1)
            time.sleep(min(espera, 30) + random.random())
    raise ultimo


def segura(fn, *args):
    try:
        return fn(*args)
    except Exception as e:
        return f"⚠️ Falha nesta etapa: {e}"


BASE = "Você integra um Conclave rigoroso. Sem bajulação, direto, em português. Não invente números: se um dado não foi informado ou verificado, diga 'não verificado'."

MODOS = {
    "Matemática B3": {
        "vereditos": "EXECUTAR / AGUARDAR GATILHO / ABORTAR",
        "foco": "proteção de capital, disciplina de execução e saída com lucro",
        "agentes": [
            ("Checador", "gemini", True,
             "Valide múltiplos, resultados, juros futuros e notícias que afetam o ativo. Cite fontes e datas. O que não achar, marque como não verificado."),
            ("Crítico Prático", "cetico", False,
             "Questione se há tentativa de adivinhar topo/fundo ou ação por impulso. Procure falhas lógicas."),
            ("Auditor", "prag", False,
             "Confira a conta: risco/retorno, preço médio, alvo e comparação com renda fixa."),
        ],
    },
    "Negócios / Projetos": {
        "vereditos": "APROVAR / AJUSTAR / VETAR",
        "foco": "tempo, escopo enxuto, compatibilidade com a stack atual e retorno real",
        "agentes": [
            ("Estrategista", "gemini", False,
             "Estruture a tese, o público e os ganhos reais."),
            ("Crítico Prático", "cetico", False,
             "Questione se está engessado, burocrático ou se realmente presta na prática."),
            ("Auditor", "prag", False,
             "Aponte furos no modelo, gargalos de execução e custos ocultos. Esforço vs retorno."),
        ],
    },
}


def rodar(sistema_extra, prov, busca, prompt):
    sis = f"{BASE} {sistema_extra}"
    if prov == "gemini":
        return segura(chamar_gemini, prompt, sis, busca)
    modelo = MODELO_CETICO if prov == "cetico" else MODELO_PRAGMATICO
    return segura(chamar_groq, modelo, prompt, sis)


st.title("⚖️ Conclave de IA")
modo = st.radio("Sala", list(MODOS), horizontal=True)
cfg = MODOS[modo]

if modo == "Matemática B3":
    c1, c2 = st.columns(2)
    ticker = c1.text_input("Ticker")
    atual = c2.text_input("Preço atual (R$)")
    pm = c1.text_input("Preço médio (R$)")
    alvo = c2.text_input("Alvo (R$)")
    duvida = st.text_area("Tese / dúvida / gatilho de saída", height=120)
    pauta = (f"Ticker: {ticker}\nPreço atual: {atual}\nPreço médio: {pm}\n"
             f"Alvo: {alvo}\nTese/dúvida: {duvida}")
    pronto = bool(ticker.strip() and duvida.strip())
else:
    pauta = st.text_area("Ideia, escopo ou problema", height=180)
    pronto = bool(pauta.strip())

if "chamadas" not in st.session_state:
    st.session_state.chamadas = 0

if st.button("Convocar Conclave", type="primary", use_container_width=True):
    if not pronto:
        st.warning("Preencha os campos principais.")
        st.stop()

    with st.status("Conclave reunido...", expanded=True) as status:
        st.write("🔹 Rodada 1: votos independentes (em paralelo)...")
        with ThreadPoolExecutor(3) as ex:
            fut = [ex.submit(rodar, f"Papel: {n}. {d} Foco: {cfg['foco']}.", p, b, pauta)
                   for n, p, b, d in cfg["agentes"]]
            votos = [f.result() for f in fut]
        r1 = "\n\n".join(f"[{a[0].upper()}]\n{v}" for a, v in zip(cfg["agentes"], votos))

        st.write("🔸 Rodada 2: críticas cruzadas...")
        pc = f"Pauta:\n{pauta}\n\nVotos:\n{r1}\n\nApresente a maior falha lógica ou ponto cego do conjunto."
        with ThreadPoolExecutor(2) as ex:
            ca = ex.submit(rodar, "Papel: crítico cruzado A. Seja cirúrgico.", "cetico", False, pc)
            cb = ex.submit(rodar, "Papel: crítico cruzado B. Seja cirúrgico.", "prag", False, pc)
            criticas = [ca.result(), cb.result()]

        st.write("⚪ Rodada 3: Fumaça Branca...")
        pv = (f"Pauta:\n{pauta}\n\n--- VOTOS ---\n{r1}\n\n--- CRÍTICAS ---\n"
              f"A: {criticas[0]}\n\nB: {criticas[1]}\n\n"
              f"Emita: 1) Decisão ({cfg['vereditos']}); 2) Condições obrigatórias; 3) Próximo passo imediato. "
              "Se alguma etapa falhou (⚠️), mencione e julgue com o que existe.")
        veredito = rodar("Você é o Decano do Conclave. Sintetize com imparcialidade.", "gemini", False, pv)
        status.update(label="Fumaça Branca! Veredito emitido.", state="complete", expanded=False)

    st.session_state.chamadas += 6
    agora = datetime.now()
    st.session_state.res = {
        "modo": modo,
        "pauta": pauta,
        "data": agora.strftime("%Y-%m-%d %H:%M"),
        "arquivo_data": agora.strftime("%Y-%m-%d_%H%M"),
        "veredito": veredito,
        "r1": r1,
        "criticas": criticas,
    }

res = st.session_state.get("res")
if res:
    t1, t2, t3 = st.tabs(["⚪ Veredito", "🔹 Rodada 1", "🔸 Críticas"])
    t1.markdown(res["veredito"])
    t2.markdown(res["r1"])
    t3.markdown(f"**Crítica A:**\n{res['criticas'][0]}\n\n---\n**Crítica B:**\n{res['criticas'][1]}")

    slug = re.sub(r"[^a-z0-9]+", "_", res["modo"].lower()).strip("_")
    nome_arquivo = f"conclave_{slug}_{res['arquivo_data']}.md"

    ata_md = f"""# Ata do Conclave de IA — {res['modo']}
**Data:** {res['data']}

## Pauta
{res['pauta']}

---

## ⚪ Veredito (Fumaça Branca)
{res['veredito']}

---

## 🔹 Rodada 1 — Votos Independentes
{res['r1']}

---

## 🔸 Rodada 2 — Críticas Cruzadas
### Crítica A
{res['criticas'][0]}

### Crítica B
{res['criticas'][1]}
"""
    st.download_button("📥 Baixar ata completa (.md)", ata_md, nome_arquivo, "text/markdown", use_container_width=True)

st.caption(f"Chamadas de API nesta sessão: {st.session_state.chamadas} · apoio à disciplina, não recomendação de investimento.")


def renderizar_linha_do_tempo(registros: list[dict]):
    """
    Exibe claramente o que cada IA falou em cada rodada até o veredito.
    Cada item em `registros` deve ter:
      - rodada: str (ex.: "Rodada 1 — Proposta Inicial")
      - agente: str (ex.: "Gemini", "Cético (Groq)", "Pragmático (Groq)")
      - modelo: str (ex.: "gemini-4-hydrogen")
      - papel: str (ex.: "Arquiteto / Analista", "Advogado do Diabo", "Juiz / Síntese")
      - texto: str
    """
    st.subheader("Linha do Tempo do Processo Decisório")
    cores = {
        "Gemini": "🔵",
        "Cético": "🔴",
        "Pragmático": "🟢",
    }
    for item in registros:
        icone = next((v for k, v in cores.items() if k.lower() in item["agente"].lower()), "⚪")
        titulo = f"{icone} **{item['rodada']}** — {item['agente']} (`{item['modelo']}`)"
        with st.expander(titulo, expanded=("veredito" in item["rodada"].lower())):
            st.caption(f"Papel: {item['papel']}")
            st.markdown(item["texto"])

def gerar_ata_identificada_md(pauta: str, sala: str, registros: list[dict]) -> str:
    linhas = [
        f"# Ata do Conclave IA — {sala}",
        f"**Pauta:** {pauta}",
        "",
        "## Registro Completo por IA e Rodada",
        "",
    ]
    for item in registros:
        linhas.extend([
            f"### {item['rodada']} — {item['agente']} (`{item['modelo']}`)",
            f"*Papel:* {item['papel']}",
            "",
            item["texto"],
            "",
            "---",
            "",
        ])
    return "\n".join(linhas)

import streamlit as st
import pandas as pd
from datetime import date, datetime, timedelta
import urllib.parse
import sqlite3
import json
import re
import hashlib
import os
import base64
import shutil

# ==========================================
# CONFIGURAÇÕES GERAIS
# ==========================================
DB_FILE = "restaurante.db"
PASTA_IMAGENS = "imagens_produtos"
LOGO_ARQUIVOS = ["logo_tempero.png", "logo_tempero.jpg", "logo_tempero.jpeg"]
STATUS_PEDIDO = ["Pendente", "Em Preparo", "Pronto p/ Retirada", "Pago / Concluído", "Cancelado"]
CATEGORIAS_ESTOQUE = ["Bebidas", "Cozinha / Estocáveis", "Verduras", "Embalagens e Marmitas"]
TIPOS_FORNECEDOR = ["Carnes", "Verduras e Legumes", "Bebidas", "Frutas / Polpas", "Embalagens",
                    "Mercearia / Grãos", "Gás", "Manutenção", "Outros"]


def senha_admin():
    try:
        return str(st.secrets["ADMIN_PASSWORD"])
    except Exception:
        return os.environ.get("ADMIN_PASSWORD", "1234")


def ler_config_bruta(chave):
    """Lê uma configuração direto do banco (usado antes do init_db)."""
    try:
        conn = sqlite3.connect(DB_FILE)
        row = conn.execute("SELECT valor FROM configuracoes WHERE chave = ?", (chave,)).fetchone()
        conn.close()
        return json.loads(row[0]) if row else {}
    except Exception:
        return {}


def obter_logo():
    """Retorna (bytes, mime) da logo: primeiro a enviada no painel, depois arquivo local."""
    cfg = ler_config_bruta("logo")
    if cfg.get("b64"):
        try:
            return base64.b64decode(cfg["b64"]), cfg.get("mime", "image/png")
        except Exception:
            pass
    for nome in LOGO_ARQUIVOS:
        if os.path.exists(nome):
            with open(nome, "rb") as f:
                return f.read(), ("image/png" if nome.endswith(".png") else "image/jpeg")
    return None, None


LOGO_BYTES, LOGO_MIME = obter_logo()

icone_pagina = "🍽️"
if LOGO_BYTES:
    try:
        import io
        from PIL import Image
        icone_pagina = Image.open(io.BytesIO(LOGO_BYTES))
    except Exception:
        icone_pagina = "🍽️"

st.set_page_config(
    page_title=ler_config_bruta("geral").get("nome_restaurante", "Restaurante"),
    page_icon=icone_pagina,
    layout="wide",
    initial_sidebar_state="collapsed",
)

os.makedirs(PASTA_IMAGENS, exist_ok=True)


# ==========================================
# BANCO DE DADOS (SQLITE)
# ==========================================
def get_db_connection():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def add_coluna(cursor, tabela, coluna, definicao):
    try:
        cursor.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {definicao}")
    except sqlite3.OperationalError:
        pass


def init_db():
    conn = get_db_connection()
    c = conn.cursor()

    c.execute("CREATE TABLE IF NOT EXISTS configuracoes (chave TEXT PRIMARY KEY, valor TEXT)")

    c.execute("""CREATE TABLE IF NOT EXISTS estoque (
        id INTEGER PRIMARY KEY AUTOINCREMENT, item TEXT, categoria TEXT,
        subcategoria TEXT DEFAULT 'Refrigerante', qtd REAL, unidade TEXT,
        preco_unitario REAL DEFAULT 5.00, consumo_por_marmita REAL, data TEXT,
        ordem INTEGER DEFAULT 99, imagem_path TEXT DEFAULT '')""")
    add_coluna(c, "estoque", "ordem", "INTEGER DEFAULT 99")
    add_coluna(c, "estoque", "imagem_path", "TEXT DEFAULT ''")

    c.execute("""CREATE TABLE IF NOT EXISTS rendimento_carnes (
        id INTEGER PRIMARY KEY AUTOINCREMENT, nome_carne TEXT, quilos_preparados REAL,
        gramas_por_porcao REAL, rendimento_total_marmitas INTEGER,
        qtd_atual_disponivel REAL, data TEXT)""")

    c.execute("""CREATE TABLE IF NOT EXISTS cupons_gastos (
        id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT, produto TEXT, quantidade REAL,
        preco REAL, uso_pessoal INTEGER DEFAULT 0, hash_cupom TEXT)""")

    c.execute("""CREATE TABLE IF NOT EXISTS fornecedores (
        id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT, telefone TEXT,
        categoria TEXT, observacao TEXT)""")
    add_coluna(c, "fornecedores", "produtos", "TEXT DEFAULT ''")
    add_coluna(c, "fornecedores", "cidade", "TEXT DEFAULT ''")
    add_coluna(c, "fornecedores", "dia_entrega", "TEXT DEFAULT ''")

    c.execute("""CREATE TABLE IF NOT EXISTS donos (
        id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT, cargo TEXT,
        contato TEXT, observacoes TEXT)""")
    add_coluna(c, "donos", "participacao", "REAL DEFAULT 0")

    c.execute("""CREATE TABLE IF NOT EXISTS pedidos (
        id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT, cliente TEXT, telefone TEXT,
        horario_retirada TEXT, pedido TEXT, total REAL, pagamento TEXT, nota_info TEXT,
        estado TEXT, estoque_baixado INTEGER DEFAULT 1)""")
    add_coluna(c, "pedidos", "itens_json", "TEXT DEFAULT '[]'")
    add_coluna(c, "pedidos", "criado_em", "TEXT DEFAULT ''")

    c.execute("SELECT COUNT(*) FROM configuracoes")
    if c.fetchone()[0] == 0:
        menu_padrao = {
            "carnes": ["Panelada", "Assado de Panela", "Costela", "Chambaril", "Frango Grelhado", "Peixe Frito"],
            "tipos_arroz": ["Arroz com feijão de caldo", "Arroz misturado / arroz baião", "Sem feijão"],
            "acompanhamentos_padrao": ["Salada", "Macarrão", "Farofa"],
            "preco_marmita": 20.00,
        }
        sucos_padrao = {
            "Acerola - Copo (300 ml)": 7.00, "Acerola - Jarra (1 L)": 14.00,
            "Cajá - Copo (300 ml)": 9.00, "Cajá - Jarra (1 L)": 18.00,
            "Maracujá - Copo (300 ml)": 10.00, "Maracujá - Jarra (1 L)": 20.00,
        }
        c.execute("INSERT INTO configuracoes VALUES ('menu_diario', ?)", (json.dumps(menu_padrao),))
        c.execute("INSERT INTO configuracoes VALUES ('precos_sucos', ?)", (json.dumps(sucos_padrao),))

    c.execute("SELECT COUNT(*) FROM estoque")
    if c.fetchone()[0] == 0:
        itens = [
            ("Coca Cola Lata 300ml", "Bebidas", "Refrigerante", 10.0, "UN", 6.00, 0.0, str(date.today()), 1, ""),
            ("Fanta Lata 300ml", "Bebidas", "Refrigerante", 20.0, "UN", 6.00, 0.0, str(date.today()), 2, ""),
            ("Água Mineral 500ml", "Bebidas", "Outros", 30.0, "UN", 4.00, 0.0, str(date.today()), 3, ""),
        ]
        c.executemany("""INSERT INTO estoque (item, categoria, subcategoria, qtd, unidade, preco_unitario,
                         consumo_por_marmita, data, ordem, imagem_path) VALUES (?,?,?,?,?,?,?,?,?,?)""", itens)

    c.execute("SELECT COUNT(*) FROM rendimento_carnes")
    if c.fetchone()[0] == 0:
        c.execute("""INSERT INTO rendimento_carnes (nome_carne, quilos_preparados, gramas_por_porcao,
                     rendimento_total_marmitas, qtd_atual_disponivel, data) VALUES (?,?,?,?,?,?)""",
                  ("Assado de Panela", 7.0, 150.0, 46, 46.0, str(date.today())))

    conn.commit()
    conn.close()


init_db()


# ==========================================
# FUNÇÕES AUXILIARES
# ==========================================
def parse_float(val):
    if isinstance(val, (int, float)):
        return float(val)
    try:
        return float(str(val).replace("R$", "").replace(",", ".").strip())
    except ValueError:
        return 0.0


def moeda(v):
    return f"R$ {float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def so_digitos(txt):
    return re.sub(r"\D", "", str(txt or ""))


def link_whatsapp(telefone, mensagem=""):
    d = so_digitos(telefone)
    if len(d) in (10, 11):
        d = "55" + d
    url = f"https://wa.me/{d}"
    if mensagem:
        url += "?text=" + urllib.parse.quote(mensagem)
    return url


def telefone_valido(txt):
    return len(so_digitos(txt)) in (10, 11)


def df_query(sql, params=()):
    conn = get_db_connection()
    df = pd.read_sql_query(sql, conn, params=params)
    conn.close()
    return df


def flash(msg, tipo="success"):
    st.session_state["_flash"] = (tipo, msg)


def mostrar_flash():
    if "_flash" in st.session_state:
        tipo, msg = st.session_state.pop("_flash")
        getattr(st, tipo)(msg)


# ----- Configurações -----
def carregar_config(chave, padrao=None):
    conn = get_db_connection()
    row = conn.execute("SELECT valor FROM configuracoes WHERE chave = ?", (chave,)).fetchone()
    conn.close()
    if row:
        return json.loads(row["valor"])
    return padrao if padrao is not None else {}


def salvar_config(chave, dados):
    conn = get_db_connection()
    conn.execute("INSERT OR REPLACE INTO configuracoes (chave, valor) VALUES (?, ?)", (chave, json.dumps(dados)))
    conn.commit()
    conn.close()


GERAL_PADRAO = {
    "nome_restaurante": "Restaurante Temperô",
    "whatsapp": "5599981370792",
    "horario_funcionamento": "Segunda a sábado, das 11h às 14h",
    "mensagem_boas_vindas": "Faça seu pedido rapidinho e retire na hora combinada. 😊",
    "pedidos_abertos": True,
    "janela_alteracao_min": 3,
    "callmebot_telefone": "",
    "callmebot_apikey": "",
}


def carregar_geral():
    g = dict(GERAL_PADRAO)
    g.update(carregar_config("geral", {}))
    return g


# ----- Estoque -----
def carregar_estoque():
    return df_query("SELECT * FROM estoque ORDER BY ordem ASC, id DESC").to_dict("records")


def salvar_item_estoque(item, categoria, subcategoria, qtd, unidade, preco_unit, consumo, data_ent, ordem, imagem_path):
    conn = get_db_connection()
    conn.execute("""INSERT INTO estoque (item, categoria, subcategoria, qtd, unidade, preco_unitario,
                    consumo_por_marmita, data, ordem, imagem_path) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                 (item, categoria, subcategoria, qtd, unidade, preco_unit, consumo, str(data_ent), ordem, imagem_path))
    conn.commit()
    conn.close()


CAMPOS_ESTOQUE = {"ordem", "qtd", "preco_unitario", "item", "imagem_path"}


def atualizar_item_estoque(id_item, campo, valor):
    if campo not in CAMPOS_ESTOQUE:
        return
    conn = get_db_connection()
    conn.execute(f"UPDATE estoque SET {campo} = ? WHERE id = ?", (valor, id_item))
    conn.commit()
    conn.close()


def deletar_item_estoque(id_item):
    conn = get_db_connection()
    conn.execute("DELETE FROM estoque WHERE id = ?", (id_item,))
    conn.commit()
    conn.close()


# ----- Carnes -----
def carregar_carnes_rendimento():
    return df_query("SELECT * FROM rendimento_carnes ORDER BY id DESC").to_dict("records")


def salvar_carne_rendimento(nome_carne, quilos, gramas_porc, data_reg):
    rendimento = int((float(quilos) * 1000.0) / float(gramas_porc)) if float(gramas_porc) > 0 else 0
    conn = get_db_connection()
    conn.execute("""INSERT INTO rendimento_carnes (nome_carne, quilos_preparados, gramas_por_porcao,
                    rendimento_total_marmitas, qtd_atual_disponivel, data) VALUES (?,?,?,?,?,?)""",
                 (nome_carne.strip(), float(quilos), float(gramas_porc), rendimento, float(rendimento), str(data_reg)))
    conn.commit()
    conn.close()


def carne_restante(nome):
    """Retorna None se a carne não é controlada; senão, quantas porções restam."""
    conn = get_db_connection()
    rows = conn.execute("SELECT qtd_atual_disponivel FROM rendimento_carnes WHERE LOWER(TRIM(nome_carne)) = ?",
                        (nome.strip().lower(),)).fetchall()
    conn.close()
    if not rows:
        return None
    return sum(max(0.0, float(r["qtd_atual_disponivel"])) for r in rows)


# ----- Baixa / estorno de estoque (feitos ao finalizar ou cancelar pedido) -----
def baixar_itens(conn, itens):
    for it in itens:
        qtd = float(it.get("quantidade", 0))
        if it.get("estoque_id"):
            conn.execute("UPDATE estoque SET qtd = MAX(0, qtd - ?) WHERE id = ?", (qtd, it["estoque_id"]))
        if it.get("carne"):
            restante = qtd
            rows = conn.execute("""SELECT id, qtd_atual_disponivel FROM rendimento_carnes
                                   WHERE LOWER(TRIM(nome_carne)) = ? AND qtd_atual_disponivel > 0
                                   ORDER BY id ASC""", (it["carne"].strip().lower(),)).fetchall()
            for r in rows:
                if restante <= 0:
                    break
                tira = min(restante, float(r["qtd_atual_disponivel"]))
                conn.execute("UPDATE rendimento_carnes SET qtd_atual_disponivel = qtd_atual_disponivel - ? WHERE id = ?",
                             (tira, r["id"]))
                restante -= tira


def estornar_itens(conn, itens):
    for it in itens:
        qtd = float(it.get("quantidade", 0))
        if it.get("estoque_id"):
            conn.execute("UPDATE estoque SET qtd = qtd + ? WHERE id = ?", (qtd, it["estoque_id"]))
        if it.get("carne"):
            r = conn.execute("""SELECT id, rendimento_total_marmitas, qtd_atual_disponivel FROM rendimento_carnes
                                WHERE LOWER(TRIM(nome_carne)) = ? ORDER BY id DESC LIMIT 1""",
                             (it["carne"].strip().lower(),)).fetchone()
            if r:
                nova = min(float(r["rendimento_total_marmitas"]), float(r["qtd_atual_disponivel"]) + qtd)
                conn.execute("UPDATE rendimento_carnes SET qtd_atual_disponivel = ? WHERE id = ?", (nova, r["id"]))


def validar_estoque(itens, antigos=None):
    """Confere se o carrinho cabe no estoque. 'antigos' = itens do pedido sendo alterado (já baixados)."""
    problemas = []
    por_estoque, por_carne, nomes = {}, {}, {}
    cred_estoque, cred_carne = {}, {}
    for it in itens:
        if it.get("estoque_id"):
            por_estoque[it["estoque_id"]] = por_estoque.get(it["estoque_id"], 0) + it["quantidade"]
            nomes[it["estoque_id"]] = it["item_principal"]
        if it.get("carne"):
            por_carne[it["carne"]] = por_carne.get(it["carne"], 0) + it["quantidade"]
    for it in (antigos or []):
        if it.get("estoque_id"):
            cred_estoque[it["estoque_id"]] = cred_estoque.get(it["estoque_id"], 0) + it["quantidade"]
        if it.get("carne"):
            cred_carne[it["carne"]] = cred_carne.get(it["carne"], 0) + it["quantidade"]
    conn = get_db_connection()
    for eid, qtd in por_estoque.items():
        row = conn.execute("SELECT item, qtd FROM estoque WHERE id = ?", (eid,)).fetchone()
        disp = (float(row["qtd"]) if row else 0) + cred_estoque.get(eid, 0)
        if disp < qtd:
            problemas.append(f"{row['item'] if row else nomes[eid]}: só restam {int(disp)} un.")
    conn.close()
    for carne, qtd in por_carne.items():
        rest = carne_restante(carne)
        if rest is not None and rest + cred_carne.get(carne, 0) < qtd:
            problemas.append(f"{carne}: só restam {int(rest + cred_carne.get(carne, 0))} porções.")
    return problemas


# ----- Pedidos -----
def carregar_pedidos():
    return df_query("SELECT * FROM pedidos ORDER BY id DESC").to_dict("records")


def salvar_pedido(data_ped, cliente, telefone, horario, pedido_str, total, pagamento, nota_info, itens):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""INSERT INTO pedidos (data, cliente, telefone, horario_retirada, pedido, total, pagamento,
                   nota_info, estado, estoque_baixado, itens_json, criado_em)
                   VALUES (?,?,?,?,?,?,?,?, 'Pendente', 1, ?, ?)""",
                (str(data_ped), cliente, telefone, horario, pedido_str, float(total), pagamento, nota_info,
                 json.dumps(itens), datetime.now().isoformat(timespec="seconds")))
    pid = cur.lastrowid
    baixar_itens(conn, itens)
    conn.commit()
    conn.close()
    return pid


def atualizar_status_pedido(id_ped, novo_estado):
    conn = get_db_connection()
    ped = conn.execute("SELECT * FROM pedidos WHERE id = ?", (id_ped,)).fetchone()
    if ped:
        itens = json.loads(ped["itens_json"] or "[]")
        if novo_estado == "Cancelado" and ped["estoque_baixado"] == 1:
            estornar_itens(conn, itens)
            conn.execute("UPDATE pedidos SET estoque_baixado = 0 WHERE id = ?", (id_ped,))
        elif novo_estado != "Cancelado" and ped["estoque_baixado"] == 0:
            baixar_itens(conn, itens)
            conn.execute("UPDATE pedidos SET estoque_baixado = 1 WHERE id = ?", (id_ped,))
        conn.execute("UPDATE pedidos SET estado = ? WHERE id = ?", (novo_estado, id_ped))
        conn.commit()
    conn.close()


def deletar_pedido(id_ped):
    atualizar_status_pedido(id_ped, "Cancelado")  # devolve estoque antes de apagar
    conn = get_db_connection()
    conn.execute("DELETE FROM pedidos WHERE id = ?", (id_ped,))
    conn.commit()
    conn.close()


def pedido_dentro_da_janela(pid, seg_janela):
    """Segundos que ainda restam para o cliente alterar/cancelar (0 = prazo encerrado)."""
    conn = get_db_connection()
    row = conn.execute("SELECT criado_em, estado FROM pedidos WHERE id = ?", (pid,)).fetchone()
    conn.close()
    if not row or row["estado"] != "Pendente" or not row["criado_em"]:
        return 0
    seg = (datetime.now() - datetime.fromisoformat(row["criado_em"])).total_seconds()
    return max(0, int(seg_janela - seg))


def atualizar_pedido(pid, cliente, telefone, horario, pedido_str, total, pagamento, nota_info, itens_novos, itens_antigos):
    conn = get_db_connection()
    estornar_itens(conn, itens_antigos)
    baixar_itens(conn, itens_novos)
    conn.execute("""UPDATE pedidos SET cliente=?, telefone=?, horario_retirada=?, pedido=?, total=?,
                    pagamento=?, nota_info=?, itens_json=? WHERE id=?""",
                 (cliente, telefone, horario, pedido_str, float(total), pagamento, nota_info,
                  json.dumps(itens_novos), pid))
    conn.commit()
    conn.close()


# ----- Fornecedores / Donos / Cupons (CRUD simples) -----
def executar(sql, params=()):
    conn = get_db_connection()
    conn.execute(sql, params)
    conn.commit()
    conn.close()


def carregar_fornecedores():
    return df_query("SELECT * FROM fornecedores ORDER BY nome COLLATE NOCASE").to_dict("records")


def carregar_donos():
    return df_query("SELECT * FROM donos ORDER BY id").to_dict("records")


def carregar_cupons():
    return df_query("SELECT * FROM cupons_gastos ORDER BY data DESC, id DESC").to_dict("records")


# ==========================================
# PEDIDO INTELIGENTE (TEXTO / VOZ)
# ==========================================
NUMEROS = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "três": 3, "quatro": 4, "cinco": 5, "seis": 6}


def quantidade_da_parte(parte):
    m = re.search(r"\b(\d+)\b", parte)
    if m:
        return max(1, min(int(m.group(1)), 20))
    for palavra, valor in NUMEROS.items():
        if re.search(rf"\b{palavra}\b", parte):
            return valor
    return 1


def processar_fala_inteligente(texto_fala, preco_marmita, precos_sucos, carnes_menu):
    itens = []
    texto = texto_fala.lower()
    partes = [p.strip() for p in re.split(r"\s+e\s+|,|;|\+|\n", texto) if p.strip()]
    for parte in partes:
        qtd = quantidade_da_parte(parte)
        achou_suco = False
        for chave, preco in precos_sucos.items():
            sabor = chave.split(" - ")[0].lower()
            if sabor in parte:
                quer_jarra = "jarra" in parte or re.search(r"\b1\s?l\b", parte)
                eh_jarra = "jarra" in chave.lower()
                if bool(quer_jarra) == eh_jarra:
                    itens.append({"tipo": "suco", "quantidade": qtd,
                                  "item_principal": f"{qtd}x Suco de {chave}",
                                  "detalhes": "Pedido rápido", "preco": float(preco) * qtd})
                    achou_suco = True
                    break
        if achou_suco:
            continue
        carne_achada = next((c for c in carnes_menu if c.lower() in parte), None)
        if carne_achada or "marmita" in parte or "refeição" in parte or "refeicao" in parte:
            carne = carne_achada or "A definir"
            itens.append({"tipo": "refeicao", "quantidade": qtd,
                          "item_principal": f"{qtd}x Marmita de {carne}",
                          "detalhes": parte.capitalize(), "preco": float(preco_marmita) * qtd,
                          "carne": carne_achada or ""})
    return itens


# ==========================================
# VISUAL (CSS + CABEÇALHO COM LOGO)
# ==========================================
MARROM = "#4A1616"
MARROM_CLARO = "#6B2222"
DOURADO = "#E8C15A"
CREME = "#FDF5D0"

st.markdown(f"""
<style>
.block-container {{ max-width: 1100px; padding-top: 1.2rem; }}
.app-header {{
    background: linear-gradient(135deg, {MARROM} 0%, {MARROM_CLARO} 100%);
    padding: 22px 16px; border-radius: 20px; color: white; text-align: center;
    box-shadow: 0 10px 25px -5px rgba(74,22,22,.45); margin-bottom: 18px;
    border-bottom: 5px solid {DOURADO};
}}
.app-header img {{ width: 110px; height: 110px; border-radius: 50%; border: 4px solid {DOURADO};
    background: {CREME}; margin-bottom: 8px; object-fit: cover; }}
.app-header h1 {{ color: {CREME} !important; font-size: 1.7rem; font-weight: 800; margin: 0; }}
.app-header p {{ color: #f1dfb0; font-size: .95rem; margin: 6px 0 0 0; }}
.stButton>button, .stDownloadButton>button {{
    border-radius: 12px !important; font-weight: 700 !important;
    background: linear-gradient(135deg, {MARROM_CLARO} 0%, {MARROM} 100%) !important;
    color: {CREME} !important; border: none !important; padding: .6rem 1.1rem !important;
    box-shadow: 0 4px 12px rgba(74,22,22,.25) !important; width: 100% !important;
}}
.stButton>button:hover {{ filter: brightness(1.15); }}
div[data-testid="stExpander"] {{ border-radius: 12px !important; border: 1px solid {DOURADO} !important; margin-bottom: 10px !important; }}
.passo {{ background: {CREME}; color: {MARROM}; border-left: 6px solid {DOURADO};
    padding: 8px 14px; border-radius: 10px; font-weight: 800; font-size: 1.05rem; margin: 10px 0; }}
.card-carrinho {{ background: {CREME}; color: {MARROM}; border: 2px solid {DOURADO};
    border-radius: 14px; padding: 10px 16px; font-weight: 700; text-align: center; margin: 8px 0; }}
.badge {{ display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: .8rem; font-weight: 700; }}
.b-Pendente {{ background:#fde68a; color:#78350f; }}
.b-EmPreparo {{ background:#bfdbfe; color:#1e3a8a; }}
.b-Pronto {{ background:#bbf7d0; color:#14532d; }}
.b-Concluido {{ background:#d1d5db; color:#111827; }}
.b-Cancelado {{ background:#fecaca; color:#7f1d1d; }}
@media (max-width: 640px) {{ .app-header h1 {{ font-size: 1.35rem; }} }}
</style>
""", unsafe_allow_html=True)


def cabecalho(titulo, subtitulo):
    img_html = ""
    if LOGO_BYTES:
        b64 = base64.b64encode(LOGO_BYTES).decode()
        img_html = f"<img src='data:{LOGO_MIME};base64,{b64}' alt='Logo'/>"
    st.markdown(f"<div class='app-header'>{img_html}<h1>{titulo}</h1><p>{subtitulo}</p></div>",
                unsafe_allow_html=True)


def badge_status(estado):
    mapa = {"Pendente": "Pendente", "Em Preparo": "EmPreparo", "Pronto p/ Retirada": "Pronto",
            "Pago / Concluído": "Concluido", "Cancelado": "Cancelado"}
    return f"<span class='badge b-{mapa.get(estado, 'Pendente')}'>{estado}</span>"


# ==========================================
# ENVIO AUTOMÁTICO PARA O WHATSAPP + TELA "MEU PEDIDO"
# ==========================================
def enviar_callmebot(telefone, apikey, texto):
    """Envia mensagem de WhatsApp ao dono via CallMeBot (serviço gratuito de terceiros)."""
    import urllib.request
    tel = so_digitos(telefone)
    if not tel or not apikey:
        return False, "Envio automático não configurado."
    url = "https://api.callmebot.com/whatsapp.php?" + urllib.parse.urlencode(
        {"phone": "+" + tel, "text": texto, "apikey": apikey})
    try:
        with urllib.request.urlopen(url, timeout=12) as r:
            corpo = r.read().decode("utf-8", "ignore")
            return (r.status == 200 and "error" not in corpo.lower()), corpo[:200]
    except Exception as e:
        return False, str(e)


def notificar_dono(texto, geral):
    tel = geral.get("callmebot_telefone") or geral.get("whatsapp")
    ok, _ = enviar_callmebot(tel, geral.get("callmebot_apikey", ""), texto)
    return ok


@st.fragment(run_every=20)
def aviso_novos_pedidos():
    n = int(df_query("SELECT COUNT(*) AS c FROM pedidos WHERE estado = 'Pendente'").iloc[0]["c"])
    anterior = st.session_state.get("_n_pend", n)
    if n > anterior:
        st.toast(f"🔔 Novo pedido chegou! Pendentes: {n}")
    st.session_state["_n_pend"] = n
    if n:
        st.warning(f"🔔 {n} pedido(s) pendente(s) aguardando você. (Esta mensagem atualiza sozinha a cada 20s)")


def tela_meu_pedido(pid, geral):
    df = df_query("SELECT * FROM pedidos WHERE id = ?", (pid,))
    if df.empty:
        st.session_state.ver_pedido_id = None
        st.rerun()
        return
    p = df.iloc[0].to_dict()
    seg_janela = int(geral["janela_alteracao_min"]) * 60
    restante = pedido_dentro_da_janela(pid, seg_janela)
    info = st.session_state.get("wa_info") or {}
    recem = info.get("pid") == pid

    st.markdown(f"<div class='passo'>📦 Pedido #{pid}</div>", unsafe_allow_html=True)
    if p["estado"] == "Cancelado":
        st.error("Este pedido foi cancelado.")
    elif recem and info.get("ok"):
        st.success("✅ Pedido enviado! O restaurante já recebeu.")
    elif recem:
        st.success("✅ Pedido registrado no sistema do restaurante!")
        st.info("Para o restaurante ser avisado agora mesmo, toque no botão abaixo e envie a mensagem.")
        st.link_button("💬 Avisar o restaurante no WhatsApp", info.get("link", ""))

    st.markdown(badge_status(p["estado"]), unsafe_allow_html=True)
    st.write(f"👤 {p['cliente']}  |  ⏰ Retirada: **{p['horario_retirada']}**")
    for linha in str(p["pedido"]).split(" | "):
        st.write(f"• {linha}")
    st.write(f"💳 {p['pagamento']}")
    st.markdown(f"### 💰 Total: {moeda(p['total'])}")

    if restante > 0:
        st.info(f"✏️ Você ainda pode alterar ou cancelar por {restante // 60}min {restante % 60:02d}s.")
        c1, c2 = st.columns(2)
        if c1.button("✏️ Alterar meu pedido"):
            itens = json.loads(p["itens_json"] or "[]")
            if any("preco" not in it for it in itens):
                st.error("Este pedido não pode ser alterado por aqui. Fale com o restaurante.")
            elif pedido_dentro_da_janela(pid, seg_janela) > 0:
                st.session_state.carrinho_atual = itens
                st.session_state.editando_pedido_id = pid
                st.session_state.ver_pedido_id = None
                flash("Ajuste o carrinho e toque em “Salvar alterações”.", "info")
                st.rerun()
        if c2.button("❌ Cancelar pedido"):
            if pedido_dentro_da_janela(pid, seg_janela) > 0:
                atualizar_status_pedido(pid, "Cancelado")
                notificar_dono(f"❌ PEDIDO #{pid} CANCELADO pelo cliente {p['cliente']}.", geral)
                flash("Pedido cancelado.", "info")
                st.rerun()
    elif p["estado"] not in ("Cancelado",):
        st.caption("O prazo para alterar já passou. Se precisar mudar algo, fale com o restaurante:")
        st.link_button("💬 Falar com o restaurante",
                       link_whatsapp(geral["whatsapp"], f"Olá! Sobre o meu pedido #{pid} ({p['cliente']})..."))

    n1, n2 = st.columns(2)
    if n1.button("🔄 Atualizar status"):
        st.rerun()
    if n2.button("🍽️ Fazer novo pedido"):
        st.session_state.ver_pedido_id = None
        st.rerun()


# ==========================================
# ESTADO DA SESSÃO
# ==========================================
for chave, valor in {"modo_admin": False, "form_refeicao_key": 0, "form_bebida_key": 0,
                     "form_suco_key": 0, "carrinho_atual": [], "ultimo_pedido_id": None,
                     "ver_pedido_id": None, "editando_pedido_id": None, "wa_info": None}.items():
    if chave not in st.session_state:
        st.session_state[chave] = valor

geral = carregar_geral()
menu_diario = carregar_config("menu_diario")
precos_sucos = carregar_config("precos_sucos")


# ==========================================
# PAINEL ADMINISTRATIVO
# ==========================================
if st.session_state.modo_admin:
    cabecalho("🔒 Painel de Gestão", f"{geral['nome_restaurante']} — tudo fica salvo permanentemente")
    mostrar_flash()
    aviso_novos_pedidos()

    if st.button("⬅️ Voltar para a Visão do Cliente"):
        st.session_state.modo_admin = False
        st.rerun()

    # ---- Resumo do dia ----
    todos_pedidos = carregar_pedidos()
    hoje = str(date.today())
    ped_hoje = [p for p in todos_pedidos if p["data"] == hoje and p["estado"] != "Cancelado"]
    pendentes = [p for p in todos_pedidos if p["estado"] in ("Pendente", "Em Preparo")]
    esgotados = [i for i in carregar_estoque() if i["categoria"] == "Bebidas" and i["qtd"] <= 0]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("📥 Pedidos hoje", len(ped_hoje))
    m2.metric("⏳ Em andamento", len(pendentes))
    m3.metric("💰 Vendas hoje", moeda(sum(p["total"] for p in ped_hoje)))
    m4.metric("🔴 Bebidas esgotadas", len(esgotados))

    (t_ped, t_card, t_est, t_carnes, t_cup, t_forn, t_donos,
     t_rel, t_caixa, t_cfg) = st.tabs([
        "📋 Pedidos", "⚙️ Cardápio", "📦 Estoque", "🥩 Carnes", "🧾 Gastos",
        "🤝 Fornecedores", "👑 Donos", "📈 Relatórios", "📊 Caixa", "🛠️ Configurações"])

    # ---------- PEDIDOS ----------
    with t_ped:
        st.markdown("#### 📥 Pedidos Recebidos")
        c1, c2 = st.columns([2, 1])
        filtro_status = c1.multiselect("Filtrar por status:", STATUS_PEDIDO, default=["Pendente", "Em Preparo", "Pronto p/ Retirada"])
        busca_ped = c2.text_input("🔍 Buscar cliente:")
        lista = [p for p in todos_pedidos
                 if (not filtro_status or p["estado"] in filtro_status)
                 and (not busca_ped or busca_ped.lower() in (p["cliente"] or "").lower())]
        if not lista:
            st.info("Nenhum pedido encontrado com esses filtros.")
        for ped in lista:
            with st.expander(f"#{ped['id']} • {ped['cliente']} • {ped['estado']} • {moeda(ped['total'])}"):
                st.markdown(badge_status(ped["estado"]), unsafe_allow_html=True)
                st.write(f"📅 {ped['data']}  |  ⏰ Retirada: **{ped['horario_retirada']}**")
                st.write(f"📱 {ped['telefone']}  |  💳 {ped['pagamento']}  |  🧾 Nota: {ped['nota_info']}")
                for linha in str(ped["pedido"]).split(" | "):
                    st.write(f"• {linha}")
                novo = st.selectbox("Status:", STATUS_PEDIDO, index=STATUS_PEDIDO.index(ped["estado"]), key=f"st_{ped['id']}")
                b1, b2, b3 = st.columns(3)
                if b1.button("💾 Salvar status", key=f"bst_{ped['id']}"):
                    atualizar_status_pedido(ped["id"], novo)
                    flash("Status atualizado!")
                    st.rerun()
                msg_cli = f"Olá, {ped['cliente']}! Seu pedido #{ped['id']} do {geral['nome_restaurante']} está: {ped['estado']}."
                b2.link_button("💬 Avisar cliente", link_whatsapp(ped["telefone"], msg_cli))
                with b3:
                    confirma = st.checkbox("Confirmar exclusão", key=f"cf_{ped['id']}")
                if confirma and st.button("🗑️ Excluir pedido", key=f"del_{ped['id']}"):
                    deletar_pedido(ped["id"])
                    flash("Pedido excluído e estoque devolvido.")
                    st.rerun()

    # ---------- CARDÁPIO ----------
    with t_card:
        st.markdown("#### 🥩 Carnes do Dia")
        novas_carnes = st.text_area("Carnes (separadas por vírgula):", value=", ".join(menu_diario["carnes"]))
        st.markdown("#### 🍚 Base do Prato")
        novos_arroz = st.text_area("Opções de base (separadas por vírgula):", value=", ".join(menu_diario["tipos_arroz"]))
        st.markdown("#### 🥗 Acompanhamentos")
        novos_acomp = st.text_area("Acompanhamentos (separados por vírgula):", value=", ".join(menu_diario["acompanhamentos_padrao"]))
        st.markdown("#### 💰 Preço da Refeição")
        preco_novo = st.number_input("Preço (R$):", value=float(menu_diario["preco_marmita"]), step=1.0)

        st.markdown("#### 🧃 Sucos Naturais")
        novos_precos = {}
        for chave_suco, preco_atual in precos_sucos.items():
            novos_precos[chave_suco] = st.number_input(f"{chave_suco} (R$):", min_value=0.0, value=float(preco_atual), step=0.5, key=f"ps_{chave_suco}")
        with st.expander("➕ Adicionar novo suco / tamanho"):
            n1, n2 = st.columns(2)
            nome_novo_suco = n1.text_input("Nome (ex: Goiaba - Copo (300 ml))", key="novo_suco_nome")
            preco_novo_suco = n2.number_input("Preço (R$)", min_value=0.0, step=0.5, key="novo_suco_preco")
        remover = st.multiselect("Remover sucos:", list(precos_sucos.keys()))

        if st.button("💾 Salvar Cardápio e Sucos", type="primary"):
            menu_diario["carnes"] = [x.strip() for x in novas_carnes.split(",") if x.strip()]
            menu_diario["tipos_arroz"] = [x.strip() for x in novos_arroz.split(",") if x.strip()]
            menu_diario["acompanhamentos_padrao"] = [x.strip() for x in novos_acomp.split(",") if x.strip()]
            menu_diario["preco_marmita"] = preco_novo
            for r in remover:
                novos_precos.pop(r, None)
            if nome_novo_suco.strip():
                novos_precos[nome_novo_suco.strip()] = preco_novo_suco
            salvar_config("menu_diario", menu_diario)
            salvar_config("precos_sucos", novos_precos)
            flash("✨ Cardápio atualizado!")
            st.rerun()

    # ---------- ESTOQUE ----------
    with t_est:
        st.markdown("#### 📦 Controle de Estoque")
        with st.form("form_novo_item_estoque", clear_on_submit=True):
            st.markdown("##### ➕ Cadastrar Novo Item")
            e1, e2, e3 = st.columns(3)
            with e1:
                nome_item = st.text_input("Nome do item (ex: Coca Mini 250ml):")
                data_item = st.date_input("Data de entrada:", value=date.today())
            with e2:
                cat_item = st.selectbox("Categoria:", CATEGORIAS_ESTOQUE)
                subcat_item = st.selectbox("Tipo de bebida:", ["Refrigerante", "Suco Natural", "Outros"])
                un_item = st.selectbox("Unidade:", ["UN", "KG", "Litros", "Pacotes"])
            with e3:
                qtd_input = st.text_input("Quantidade inicial:", value="15")
                preco_input = st.text_input("Preço de venda (R$):", value="5.00")
                ordem_input = st.number_input("Ordem de exibição:", min_value=1, value=1, step=1)
            foto = st.file_uploader("Foto do produto (opcional):", type=["jpg", "jpeg", "png"])
            if st.form_submit_button("💾 Salvar no Estoque", type="primary"):
                if not nome_item.strip():
                    st.error("Informe o nome do item.")
                else:
                    caminho = ""
                    if foto:
                        dados = foto.getvalue()
                        caminho = os.path.join(PASTA_IMAGENS, f"{hashlib.md5(dados).hexdigest()}_{foto.name}")
                        with open(caminho, "wb") as f:
                            f.write(dados)
                    salvar_item_estoque(nome_item.strip(), cat_item, subcat_item, parse_float(qtd_input), un_item,
                                        parse_float(preco_input), 0.0, data_item, int(ordem_input), caminho)
                    flash("✨ Item salvo!")
                    st.rerun()

        st.divider()
        f1, f2 = st.columns([2, 1])
        cat_sel = f1.radio("Categoria:", CATEGORIAS_ESTOQUE, horizontal=True)
        busca_est = f2.text_input("🔍 Buscar item:", key="busca_est")
        for it in carregar_estoque():
            if it["categoria"] != cat_sel or (busca_est and busca_est.lower() not in it["item"].lower()):
                continue
            a1, a2, a3, a4, a5 = st.columns([2, 1, 1, 1, 1])
            with a1:
                st.write(f"**{it['item']}**")
                if it["qtd"] <= 0:
                    st.caption("🔴 ESGOTADO")
                elif it["qtd"] <= 5:
                    st.caption("🟠 Estoque baixo")
            nova_ordem = a2.number_input("Ordem", value=int(it.get("ordem") or 99), step=1, key=f"ordem_{it['id']}")
            nova_qtd = a3.number_input("Qtd", value=float(it["qtd"]), step=1.0, key=f"est_qtd_{it['id']}")
            novo_preco = a4.number_input("Preço R$", value=float(it.get("preco_unitario") or 0), step=0.5, key=f"est_preco_{it['id']}")
            mudou = False
            if nova_ordem != int(it.get("ordem") or 99):
                atualizar_item_estoque(it["id"], "ordem", nova_ordem); mudou = True
            if nova_qtd != float(it["qtd"]):
                atualizar_item_estoque(it["id"], "qtd", nova_qtd); mudou = True
            if novo_preco != float(it.get("preco_unitario") or 0):
                atualizar_item_estoque(it["id"], "preco_unitario", novo_preco); mudou = True
            with a5:
                if st.button("🗑️ Deletar", key=f"del_est_{it['id']}"):
                    deletar_item_estoque(it["id"])
                    st.rerun()
            if mudou:
                st.rerun()
            st.markdown("---")

    # ---------- CARNES ----------
    with t_carnes:
        st.markdown("#### 🥩 Rendimento de Carnes")
        st.caption("Registre o preparo do dia. As porções diminuem sozinhas a cada pedido e a carne some do cardápio quando acabar.")
        with st.form("form_rendimento", clear_on_submit=True):
            r1, r2 = st.columns(2)
            nome_c = r1.selectbox("Carne:", menu_diario["carnes"]) if menu_diario["carnes"] else r1.text_input("Carne:")
            quilos = r1.text_input("Quilos preparados:", value="7.0")
            gramas = r2.text_input("Gramas por porção:", value="150")
            data_c = r2.date_input("Data:", value=date.today())
            if st.form_submit_button("💾 Salvar Rendimento", type="primary"):
                q, g = parse_float(quilos), parse_float(gramas)
                if q <= 0 or g <= 0:
                    st.error("Quilos e gramas precisam ser maiores que zero.")
                else:
                    salvar_carne_rendimento(nome_c, q, g, data_c)
                    flash(f"Salvo! Rende cerca de {int(q * 1000 / g)} porções.")
                    st.rerun()
        st.divider()
        for cr in carregar_carnes_rendimento():
            k1, k2, k3 = st.columns([3, 1.5, 1])
            k1.write(f"**{cr['nome_carne']}** — {cr['data']} ({cr['quilos_preparados']} kg, {int(cr['gramas_por_porcao'])} g/porção)")
            nova = k2.number_input("Restam", min_value=0.0, value=float(cr["qtd_atual_disponivel"]), step=1.0, key=f"cr_{cr['id']}")
            if nova != float(cr["qtd_atual_disponivel"]):
                executar("UPDATE rendimento_carnes SET qtd_atual_disponivel = ? WHERE id = ?", (nova, cr["id"]))
                st.rerun()
            if k3.button("🗑️", key=f"delcr_{cr['id']}"):
                executar("DELETE FROM rendimento_carnes WHERE id = ?", (cr["id"],))
                st.rerun()

    # ---------- CUPONS E GASTOS ----------
    with t_cup:
        st.markdown("#### 🧾 Cupons e Gastos")
        with st.form("form_cupom", clear_on_submit=True):
            g1, g2 = st.columns(2)
            data_g = g1.date_input("Data da compra:", value=date.today())
            produto_g = g1.text_input("Produto / descrição:")
            qtd_g = g2.text_input("Quantidade:", value="1")
            preco_g = g2.text_input("Valor total (R$):")
            pessoal = st.checkbox("É uso pessoal (não entra nos gastos do restaurante)")
            if st.form_submit_button("💾 Registrar gasto", type="primary"):
                valor = parse_float(preco_g)
                if not produto_g.strip() or valor <= 0:
                    st.error("Informe o produto e um valor maior que zero.")
                else:
                    h = hashlib.md5(f"{data_g}{produto_g.strip().lower()}{parse_float(qtd_g)}{valor}".encode()).hexdigest()
                    if df_query("SELECT id FROM cupons_gastos WHERE hash_cupom = ?", (h,)).shape[0]:
                        st.warning("Esse gasto já foi registrado (mesma data, produto e valor).")
                    else:
                        executar("INSERT INTO cupons_gastos (data, produto, quantidade, preco, uso_pessoal, hash_cupom) VALUES (?,?,?,?,?,?)",
                                 (str(data_g), produto_g.strip(), parse_float(qtd_g), valor, int(pessoal), h))
                        flash("Gasto registrado!")
                        st.rerun()

        cupons = carregar_cupons()
        if cupons:
            df_c = pd.DataFrame(cupons)
            df_c["mes"] = df_c["data"].str[:7]
            mes_sel = st.selectbox("Mês:", ["Todos"] + sorted(df_c["mes"].unique(), reverse=True))
            if mes_sel != "Todos":
                df_c = df_c[df_c["mes"] == mes_sel]
            emp = df_c[df_c["uso_pessoal"] == 0]["preco"].sum()
            pes = df_c[df_c["uso_pessoal"] == 1]["preco"].sum()
            x1, x2 = st.columns(2)
            x1.metric("🏪 Gastos do restaurante", moeda(emp))
            x2.metric("👤 Uso pessoal", moeda(pes))
            for _, row in df_c.iterrows():
                y1, y2, y3 = st.columns([4, 1.5, 1])
                y1.write(f"{'👤' if row['uso_pessoal'] else '🏪'} **{row['produto']}** — {row['data']} (x{row['quantidade']:g})")
                y2.write(moeda(row["preco"]))
                if y3.button("🗑️", key=f"delcup_{row['id']}"):
                    executar("DELETE FROM cupons_gastos WHERE id = ?", (int(row["id"]),))
                    st.rerun()
        else:
            st.info("Nenhum gasto registrado ainda.")

    # ---------- FORNECEDORES ----------
    with t_forn:
        st.markdown("#### 🤝 Fornecedores")
        with st.form("form_forn", clear_on_submit=True):
            p1, p2 = st.columns(2)
            nome_f = p1.text_input("Nome do fornecedor:")
            tel_f = p1.text_input("Telefone / WhatsApp com DDD:")
            cidade_f = p1.text_input("Cidade:")
            tipo_f = p2.selectbox("Tipo de serviço:", TIPOS_FORNECEDOR)
            dia_f = p2.text_input("Dia de entrega (ex: Terça e Sexta):")
            produtos_f = p2.text_area("O que compramos dele:", height=68)
            obs_f = st.text_input("Observação (prazo de pagamento, preço combinado...):")
            if st.form_submit_button("💾 Salvar fornecedor", type="primary"):
                if not nome_f.strip():
                    st.error("Informe o nome do fornecedor.")
                elif tel_f and not telefone_valido(tel_f):
                    st.error("Telefone inválido. Use DDD + número.")
                else:
                    executar("INSERT INTO fornecedores (nome, telefone, categoria, observacao, produtos, cidade, dia_entrega) VALUES (?,?,?,?,?,?,?)",
                             (nome_f.strip(), tel_f.strip(), tipo_f, obs_f.strip(), produtos_f.strip(), cidade_f.strip(), dia_f.strip()))
                    flash("Fornecedor cadastrado!")
                    st.rerun()

        st.divider()
        lista_f = carregar_fornecedores()
        busca_f = st.text_input("🔍 Buscar fornecedor (nome, tipo ou produto):")
        lista_f = [f for f in lista_f if not busca_f or busca_f.lower() in
                   f"{f['nome']} {f['categoria']} {f.get('produtos', '')}".lower()]
        if not lista_f:
            st.info("Nenhum fornecedor cadastrado.")
        for f in lista_f:
            with st.expander(f"{f['nome']} • {f['categoria']} • {f.get('cidade') or '-'}"):
                st.write(f"📱 {f['telefone'] or '-'}  |  🚚 Entrega: {f.get('dia_entrega') or '-'}")
                st.write(f"📦 Fornece: {f.get('produtos') or '-'}")
                st.write(f"📝 {f['observacao'] or '-'}")
                if f["telefone"]:
                    st.link_button("💬 Chamar no WhatsApp", link_whatsapp(f["telefone"], f"Olá, {f['nome']}! Aqui é do {geral['nome_restaurante']}."))
                with st.form(f"edit_f_{f['id']}"):
                    en = st.text_input("Nome", value=f["nome"])
                    et = st.text_input("Telefone", value=f["telefone"] or "")
                    ec = st.text_input("Cidade", value=f.get("cidade") or "")
                    ep = st.text_area("O que fornece", value=f.get("produtos") or "")
                    ed = st.text_input("Dia de entrega", value=f.get("dia_entrega") or "")
                    eo = st.text_input("Observação", value=f["observacao"] or "")
                    if st.form_submit_button("💾 Atualizar"):
                        executar("UPDATE fornecedores SET nome=?, telefone=?, cidade=?, produtos=?, dia_entrega=?, observacao=? WHERE id=?",
                                 (en, et, ec, ep, ed, eo, f["id"]))
                        flash("Fornecedor atualizado!")
                        st.rerun()
                if st.checkbox("Confirmar exclusão", key=f"cfdf_{f['id']}") and st.button("🗑️ Excluir fornecedor", key=f"delf_{f['id']}"):
                    executar("DELETE FROM fornecedores WHERE id = ?", (f["id"],))
                    st.rerun()

    # ---------- DONOS ----------
    with t_donos:
        st.markdown("#### 👑 Donos e Sócios")
        with st.form("form_donos", clear_on_submit=True):
            d1, d2 = st.columns(2)
            nome_d = d1.text_input("Nome:")
            cargo_d = d1.text_input("Cargo / função:")
            contato_d = d2.text_input("Telefone / contato:")
            part_d = d2.number_input("Participação (%)", min_value=0.0, max_value=100.0, step=5.0)
            obs_d = st.text_input("Observações:")
            if st.form_submit_button("💾 Salvar dono / sócio", type="primary"):
                if not nome_d.strip():
                    st.error("Informe o nome.")
                else:
                    executar("INSERT INTO donos (nome, cargo, contato, observacoes, participacao) VALUES (?,?,?,?,?)",
                             (nome_d.strip(), cargo_d.strip(), contato_d.strip(), obs_d.strip(), part_d))
                    flash("Cadastrado!")
                    st.rerun()
        donos = carregar_donos()
        if not donos:
            st.info("Nenhum dono cadastrado.")
        else:
            soma = sum(float(d.get("participacao") or 0) for d in donos)
            if soma > 100:
                st.warning(f"A soma das participações está em {soma:.0f}% (passou de 100%).")
        for d in donos:
            with st.expander(f"{d['nome']} • {d['cargo'] or 'Sócio'} • {float(d.get('participacao') or 0):.0f}%"):
                st.write(f"📱 {d['contato'] or '-'}  |  📝 {d['observacoes'] or '-'}")
                if d["contato"]:
                    st.link_button("💬 WhatsApp", link_whatsapp(d["contato"]))
                with st.form(f"edit_d_{d['id']}"):
                    nn = st.text_input("Nome", value=d["nome"])
                    nc = st.text_input("Cargo", value=d["cargo"] or "")
                    nt = st.text_input("Contato", value=d["contato"] or "")
                    npart = st.number_input("Participação (%)", 0.0, 100.0, float(d.get("participacao") or 0), step=5.0)
                    no = st.text_input("Observações", value=d["observacoes"] or "")
                    if st.form_submit_button("💾 Atualizar"):
                        executar("UPDATE donos SET nome=?, cargo=?, contato=?, participacao=?, observacoes=? WHERE id=?",
                                 (nn, nc, nt, npart, no, d["id"]))
                        flash("Atualizado!")
                        st.rerun()
                if st.checkbox("Confirmar exclusão", key=f"cfdd_{d['id']}") and st.button("🗑️ Excluir", key=f"deld_{d['id']}"):
                    executar("DELETE FROM donos WHERE id = ?", (d["id"],))
                    st.rerun()

    # ---------- RELATÓRIOS ----------
    with t_rel:
        st.markdown("#### 📈 Relatórios")
        periodo = st.radio("Período:", ["Últimos 7 dias", "Últimos 30 dias", "Tudo"], horizontal=True)
        validos = [p for p in todos_pedidos if p["estado"] != "Cancelado"]
        if periodo != "Tudo":
            limite = str(date.today() - timedelta(days=7 if "7" in periodo else 30))
            validos = [p for p in validos if p["data"] >= limite]
        if not validos:
            st.info("Ainda não há vendas nesse período.")
        else:
            df = pd.DataFrame(validos)
            total = df["total"].sum()
            gastos_emp = sum(c["preco"] for c in carregar_cupons() if not c["uso_pessoal"]
                             and (periodo == "Tudo" or c["data"] >= limite))
            r1, r2, r3, r4 = st.columns(4)
            r1.metric("Vendas", moeda(total))
            r2.metric("Pedidos", len(df))
            r3.metric("Ticket médio", moeda(total / len(df)))
            r4.metric("Resultado (vendas − gastos)", moeda(total - gastos_emp))
            st.markdown("**Vendas por dia**")
            st.bar_chart(df.groupby("data")["total"].sum())
            cc1, cc2 = st.columns(2)
            with cc1:
                st.markdown("**Por forma de pagamento**")
                st.bar_chart(df.groupby("pagamento")["total"].sum())
            with cc2:
                st.markdown("**Pedidos por status (todos)**")
                st.bar_chart(pd.DataFrame(todos_pedidos)["estado"].value_counts())
            contagem = {}
            for p in validos:
                for it in json.loads(p.get("itens_json") or "[]"):
                    nome = it.get("carne") or it.get("item_principal", "")
                    nome = re.sub(r"^\d+x\s*", "", nome)
                    contagem[nome] = contagem.get(nome, 0) + it.get("quantidade", 0)
            if contagem:
                st.markdown("**Itens mais vendidos**")
                st.bar_chart(pd.Series(contagem).sort_values(ascending=False).head(10))
            st.download_button("⬇️ Baixar pedidos (CSV)", df.drop(columns=["itens_json"], errors="ignore").to_csv(index=False).encode("utf-8-sig"),
                               file_name="pedidos.csv", mime="text/csv")

    # ---------- CAIXA ----------
    with t_caixa:
        st.markdown("#### 📊 Fechamento de Caixa")
        data_caixa = st.date_input("Data do caixa:", value=date.today())
        concl = [p for p in todos_pedidos if p["data"] == str(data_caixa) and p["estado"] == "Pago / Concluído"]
        abertos = [p for p in todos_pedidos if p["data"] == str(data_caixa) and p["estado"] in ("Pendente", "Em Preparo", "Pronto p/ Retirada")]
        gastos_dia = sum(c["preco"] for c in carregar_cupons() if c["data"] == str(data_caixa) and not c["uso_pessoal"])
        total_dia = sum(p["total"] for p in concl)
        k1, k2, k3 = st.columns(3)
        k1.metric("💰 Vendido (concluídos)", moeda(total_dia))
        k2.metric("🧾 Gastos do dia", moeda(gastos_dia))
        k3.metric("✅ Saldo", moeda(total_dia - gastos_dia))
        if abertos:
            st.warning(f"Existem {len(abertos)} pedido(s) deste dia ainda não concluídos ({moeda(sum(p['total'] for p in abertos))}).")
        if concl:
            st.markdown("**Por forma de pagamento**")
            por_pg = pd.DataFrame(concl).groupby("pagamento")["total"].sum()
            for forma, valor in por_pg.items():
                st.write(f"• {forma}: **{moeda(valor)}**")
            resumo = (f"Fechamento {data_caixa.strftime('%d/%m/%Y')} - {geral['nome_restaurante']}\n"
                      f"Vendido: {moeda(total_dia)}\nGastos: {moeda(gastos_dia)}\nSaldo: {moeda(total_dia - gastos_dia)}")
            st.link_button("📤 Enviar fechamento por WhatsApp", f"https://wa.me/?text={urllib.parse.quote(resumo)}")

    # ---------- CONFIGURAÇÕES / BACKUP ----------
    with t_cfg:
        st.markdown("#### 🛠️ Dados do Restaurante")
        nome_r = st.text_input("Nome do restaurante:", value=geral["nome_restaurante"])
        wa_r = st.text_input("WhatsApp que recebe os pedidos (com 55 + DDD):", value=geral["whatsapp"])
        hor_r = st.text_input("Horário de funcionamento:", value=geral["horario_funcionamento"])
        msg_r = st.text_input("Mensagem de boas-vindas:", value=geral["mensagem_boas_vindas"])
        abertos_r = st.toggle("Receber pedidos agora", value=geral["pedidos_abertos"])
        janela_r = st.number_input("Minutos que o cliente pode alterar/cancelar o pedido:", min_value=0, max_value=30,
                                   value=int(geral["janela_alteracao_min"]), step=1)
        st.markdown("##### 📲 Envio automático do pedido para o WhatsApp do restaurante")
        with st.expander("Como ativar (grátis, cerca de 2 minutos)"):
            st.markdown(
                "O site não consegue enviar WhatsApp sozinho sem um serviço de envio. Esta opção usa o **CallMeBot**, "
                "um serviço gratuito de terceiros (não oficial do WhatsApp).\n\n"
                "1. Acesse **callmebot.com/blog/free-api-whatsapp-messages/** e siga o passo a passo: "
                "você salva o contato do bot e manda uma mensagem de autorização pelo WhatsApp.\n"
                "2. O bot responde com uma **chave (apikey)**.\n"
                "3. Cole abaixo o número que vai receber os pedidos (com 55 + DDD) e a chave, salve e use o botão de teste.\n\n"
                "Sem isso, o pedido continua indo para o painel, e o cliente vê um botão para avisar o restaurante pelo WhatsApp.")
        cb_tel = st.text_input("Número que recebe os pedidos (55 + DDD + número):",
                               value=geral.get("callmebot_telefone") or geral["whatsapp"])
        cb_key = st.text_input("Chave (apikey) do CallMeBot:", value=geral.get("callmebot_apikey", ""), type="password")
        if st.button("🧪 Enviar mensagem de teste"):
            ok_t, resp_t = enviar_callmebot(cb_tel, cb_key, f"✅ Teste do sistema {nome_r}: envio automático funcionando!")
            (st.success if ok_t else st.error)("Mensagem de teste enviada! Veja seu WhatsApp." if ok_t else f"Não foi possível enviar: {resp_t}")
        if st.button("💾 Salvar configurações", type="primary"):
            salvar_config("geral", {"nome_restaurante": nome_r, "whatsapp": so_digitos(wa_r),
                                    "horario_funcionamento": hor_r, "mensagem_boas_vindas": msg_r,
                                    "pedidos_abertos": abertos_r,
                                    "janela_alteracao_min": int(janela_r),
                                    "callmebot_telefone": so_digitos(cb_tel),
                                    "callmebot_apikey": cb_key.strip()})
            flash("Configurações salvas!")
            st.rerun()

        st.divider()
        st.markdown("#### 🖼️ Logo / Marca do Restaurante")
        st.caption("Aparece no topo do sistema e no ícone da aba. Use uma imagem quadrada, de preferência PNG.")
        if LOGO_BYTES:
            st.image(LOGO_BYTES, width=120)
        nova_logo = st.file_uploader("Enviar nova logo:", type=["png", "jpg", "jpeg"], key="upload_logo")
        l1, l2 = st.columns(2)
        if nova_logo and l1.button("💾 Usar esta logo", type="primary"):
            try:
                import io
                from PIL import Image, ImageOps
                img = ImageOps.exif_transpose(Image.open(io.BytesIO(nova_logo.getvalue()))).convert("RGBA")
                img.thumbnail((400, 400))
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                salvar_config("logo", {"b64": base64.b64encode(buf.getvalue()).decode(), "mime": "image/png"})
                flash("Logo atualizada!")
                st.rerun()
            except Exception:
                st.error("Não consegui ler essa imagem. Tente outra (PNG ou JPG).")
        if LOGO_BYTES and l2.button("🗑️ Remover logo"):
            salvar_config("logo", {})
            for nome in LOGO_ARQUIVOS:
                pass
            flash("Logo removida. (Se existir logo_tempero.png no GitHub, ela volta a ser usada.)")
            st.rerun()

        st.divider()
        st.markdown("#### 💾 Backup e Restauração")
        st.caption("Baixe o backup com frequência. Em hospedagens gratuitas o banco pode ser reiniciado.")
        if os.path.exists(DB_FILE):
            with open(DB_FILE, "rb") as f:
                st.download_button("⬇️ Baixar backup completo", f.read(),
                                   file_name=f"backup_restaurante_{date.today()}.db")
        arq = st.file_uploader("Restaurar a partir de um backup (.db):", type=["db"])
        if arq and st.checkbox("Entendo que isso substitui TODOS os dados atuais"):
            if st.button("♻️ Restaurar agora"):
                dados = arq.getvalue()
                if not dados.startswith(b"SQLite format 3"):
                    st.error("Esse arquivo não é um banco SQLite válido.")
                else:
                    shutil.copy(DB_FILE, DB_FILE + ".antes_da_restauracao")
                    with open(DB_FILE, "wb") as f:
                        f.write(dados)
                    init_db()
                    flash("Backup restaurado com sucesso!")
                    st.rerun()

# ==========================================
# VISÃO DO CLIENTE
# ==========================================
else:
    cabecalho(f"🍽️ {geral['nome_restaurante']}", geral["mensagem_boas_vindas"])
    st.caption(f"🕒 {geral['horario_funcionamento']}")
    mostrar_flash()

    if st.session_state.ver_pedido_id:
        tela_meu_pedido(st.session_state.ver_pedido_id, geral)
    elif not geral["pedidos_abertos"]:
        st.warning("😴 No momento não estamos recebendo pedidos. Volte no nosso horário de funcionamento!")
    else:
        # --- Acompanhar pedido já feito ---
        if st.session_state.ultimo_pedido_id and not st.session_state.editando_pedido_id:
            if st.button(f"📦 Ver meu pedido #{st.session_state.ultimo_pedido_id}"):
                st.session_state.ver_pedido_id = st.session_state.ultimo_pedido_id
                st.rerun()
        if not st.session_state.editando_pedido_id:
            with st.expander("🔎 Já fez um pedido? Acompanhe aqui"):
                lk1, lk2 = st.columns(2)
                num_busca = lk1.text_input("Número do pedido:", key="busca_num")
                tel_busca = lk2.text_input("Seu WhatsApp (o mesmo do pedido):", key="busca_tel")
                if st.button("Ver pedido", key="btn_busca_ped"):
                    if so_digitos(num_busca) and so_digitos(tel_busca):
                        achou = df_query("SELECT id FROM pedidos WHERE id = ? AND telefone = ?",
                                         (int(so_digitos(num_busca)), so_digitos(tel_busca)))
                        if achou.empty:
                            st.error("Não encontrei esse pedido. Confira o número e o telefone.")
                        else:
                            st.session_state.ver_pedido_id = int(achou.iloc[0]["id"])
                            st.rerun()
                    else:
                        st.error("Preencha o número do pedido e o telefone.")
        else:
            st.info(f"✏️ Você está alterando o pedido #{st.session_state.editando_pedido_id}. "
                    "Ajuste o carrinho e toque em “Salvar alterações”.")
            if st.button("Desistir da alteração"):
                st.session_state.ver_pedido_id = st.session_state.editando_pedido_id
                st.session_state.editando_pedido_id = None
                st.session_state.carrinho_atual = []
                st.rerun()

        # --- Passo 1: dados ---
        st.markdown("<div class='passo'>1️⃣ Seus dados</div>", unsafe_allow_html=True)
        cc1, cc2, cc3 = st.columns([2, 2, 1])
        nome_cliente = cc1.text_input("Seu nome:", key="cli_nome")
        telefone_cliente = cc2.text_input("WhatsApp com DDD:", placeholder="(99) 99999-9999", key="cli_tel")
        horario_retirada = cc3.text_input("Retirada às:", value="12:00", key="cli_hora")

        dados_ok = bool(nome_cliente.strip()) and telefone_valido(telefone_cliente)

        def exige_dados():
            if not nome_cliente.strip():
                st.error("Preencha seu nome.")
            elif not telefone_valido(telefone_cliente):
                st.error("Informe um telefone válido com DDD.")
            else:
                return True
            return False

        # --- Resumo do carrinho sempre visível ---
        n_itens = sum(i["quantidade"] for i in st.session_state.carrinho_atual)
        total_prev = sum(i["preco"] for i in st.session_state.carrinho_atual)
        st.markdown(f"<div class='card-carrinho'>🛒 {n_itens} item(ns) no carrinho • {moeda(total_prev)} — "
                    f"role até o final para finalizar</div>", unsafe_allow_html=True)

        st.markdown("<div class='passo'>2️⃣ Escolha o que vai pedir</div>", unsafe_allow_html=True)
        modo = st.radio("Como prefere pedir?", ["🍛 Refeições", "🥤 Bebidas", "🧃 Sucos", "🎙️ Pedido rápido (escrever/falar)"],
                        horizontal=True, label_visibility="collapsed", key="modo_pedido_radio")

        # ===== REFEIÇÕES =====
        if modo == "🍛 Refeições":
            k = st.session_state.form_refeicao_key
            carnes_ok = []
            for carne in menu_diario.get("carnes", []):
                rest = carne_restante(carne)
                if rest is None or rest > 0:
                    carnes_ok.append((carne, rest))
            if not carnes_ok:
                st.warning("Hoje todas as carnes acabaram. 😕")
            else:
                nomes_carne = [c for c, _ in carnes_ok]
                mapa_rest = dict(carnes_ok)
                q1, q2 = st.columns([1, 3])
                carne_escolhida = q2.selectbox("Carne:", nomes_carne, key=f"carne_sel_{k}")
                rest_sel = mapa_rest.get(carne_escolhida)
                max_q = int(rest_sel) if rest_sel is not None else 20
                quantidade = q1.number_input("Quantas?", min_value=0, max_value=max(max_q, 1), value=0, step=1, key=f"qtd_marmita_{k}")
                if rest_sel is not None and rest_sel <= 5:
                    st.caption(f"⚠️ Restam só {int(rest_sel)} porções de {carne_escolhida}!")
                base = st.radio("Base do prato:", menu_diario["tipos_arroz"], horizontal=True, key=f"base_sel_{k}")
                st.write("Acompanhamentos (desmarque o que não quiser):")
                removidos = []
                cols_a = st.columns(3)
                for idx, ac in enumerate(menu_diario["acompanhamentos_padrao"]):
                    if not cols_a[idx % 3].checkbox(ac, value=True, key=f"acomp_{ac}_{k}"):
                        removidos.append(ac)
                obs = st.text_input("Observação (ex: sem pimenta, bem passado):", key=f"obs_input_{k}")
                st.write(f"Valor: **{moeda(float(menu_diario['preco_marmita']) * quantidade)}**")
                if st.button("➕ Adicionar ao carrinho", type="primary", key=f"add_ref_{k}"):
                    if exige_dados():
                        if quantidade <= 0:
                            st.error("Escolha pelo menos 1 refeição.")
                        else:
                            detalhes = []
                            if removidos:
                                detalhes.append("Sem " + ", ".join(removidos))
                            if obs.strip():
                                detalhes.append(obs.strip())
                            st.session_state.carrinho_atual.append({
                                "tipo": "refeicao", "quantidade": quantidade, "carne": carne_escolhida,
                                "item_principal": f"{quantidade}x {carne_escolhida} — {base}",
                                "detalhes": " | ".join(detalhes),
                                "preco": float(menu_diario["preco_marmita"]) * quantidade})
                            st.session_state.form_refeicao_key += 1
                            flash("✅ Refeição adicionada ao carrinho!")
                            st.rerun()

        # ===== BEBIDAS =====
        elif modo == "🥤 Bebidas":
            termo = st.text_input("🔍 Pesquisar bebida...", key="busca_bebida_cliente").lower()
            bebidas = [i for i in carregar_estoque() if i["categoria"] == "Bebidas" and i["qtd"] > 0
                       and (not termo or termo in i["item"].lower())]
            if not bebidas:
                st.info("Nenhuma bebida encontrada.")
            else:
                kb = st.session_state.form_bebida_key
                cols_grid = st.columns(3)
                for idx, r in enumerate(bebidas):
                    with cols_grid[idx % 3]:
                        with st.container(border=True):
                            st.markdown(f"**{r['item']}**")
                            if r.get("imagem_path") and os.path.exists(r["imagem_path"]):
                                st.image(r["imagem_path"], width=110)
                            st.write(f"**{moeda(r['preco_unitario'])}** • {int(r['qtd'])} disponíveis")
                            qtd_c = st.number_input("Qtd:", min_value=0, max_value=int(r["qtd"]), value=0, step=1, key=f"grid_qtd_{r['id']}_{kb}")
                            if st.button("Adicionar", key=f"btn_add_bev_{r['id']}_{kb}"):
                                if exige_dados():
                                    if qtd_c <= 0:
                                        st.error("Escolha a quantidade.")
                                    else:
                                        st.session_state.carrinho_atual.append({
                                            "tipo": "bebida", "quantidade": qtd_c, "estoque_id": r["id"],
                                            "item_principal": f"{qtd_c}x {r['item']}", "detalhes": "",
                                            "preco": float(r["preco_unitario"]) * qtd_c})
                                        st.session_state.form_bebida_key += 1
                                        flash(f"✅ {qtd_c}x {r['item']} adicionado!")
                                        st.rerun()

        # ===== SUCOS =====
        elif modo == "🧃 Sucos":
            ks = st.session_state.form_suco_key
            cols_s = st.columns(2)
            for idx, (chave_suco, preco_suco) in enumerate(precos_sucos.items()):
                with cols_s[idx % 2]:
                    with st.container(border=True):
                        st.markdown(f"**{chave_suco}**")
                        st.write(f"**{moeda(preco_suco)}**")
                        qtd_s = st.number_input("Qtd:", min_value=0, value=0, step=1, key=f"suco_qtd_{chave_suco}_{ks}")
                        if st.button("Adicionar", key=f"btn_add_suco_{chave_suco}_{ks}"):
                            if exige_dados():
                                if qtd_s <= 0:
                                    st.error("Escolha a quantidade.")
                                else:
                                    st.session_state.carrinho_atual.append({
                                        "tipo": "suco", "quantidade": qtd_s,
                                        "item_principal": f"{qtd_s}x Suco {chave_suco}", "detalhes": "",
                                        "preco": float(preco_suco) * qtd_s})
                                    st.session_state.form_suco_key += 1
                                    flash(f"✅ {qtd_s}x {chave_suco} adicionado!")
                                    st.rerun()

        # ===== PEDIDO RÁPIDO =====
        else:
            st.caption("Exemplo: *2 costela, 1 assado de panela e suco de acerola jarra*")
            texto_fala = st.text_area("Digite (ou use o microfone do teclado) o seu pedido:")
            if st.button("⚡ Montar meu pedido"):
                if exige_dados():
                    novos = processar_fala_inteligente(texto_fala, float(menu_diario["preco_marmita"]),
                                                       precos_sucos, menu_diario.get("carnes", []))
                    if not novos:
                        st.warning("Não consegui entender. Tente citar a carne ou o suco, ou use as outras opções.")
                    else:
                        st.session_state.carrinho_atual.extend(novos)
                        flash(f"✅ {len(novos)} item(ns) adicionados! Confira no carrinho abaixo.")
                        st.rerun()

        # ===== CARRINHO =====
        st.divider()
        st.markdown("<div class='passo'>3️⃣ Confira e finalize</div>", unsafe_allow_html=True)
        if not st.session_state.carrinho_atual:
            st.info("Seu carrinho está vazio. Escolha algo acima. 👆")
        else:
            total_geral = 0.0
            for i, item in enumerate(st.session_state.carrinho_atual):
                with st.container(border=True):
                    l1, l2, l3 = st.columns([4, 1.4, 1.2])
                    l1.write(f"**{item['item_principal']}**")
                    if item.get("detalhes"):
                        l1.caption(item["detalhes"])
                    l2.write(moeda(item["preco"]))
                    if l3.button("Remover", key=f"rem_{i}"):
                        st.session_state.carrinho_atual.pop(i)
                        st.rerun()
                total_geral += item["preco"]

            st.markdown(f"### 💰 Total: {moeda(total_geral)}")
            fp1, fp2 = st.columns(2)
            forma_pagamento = fp1.selectbox("Forma de pagamento:", ["Pix", "Dinheiro", "Cartão na Retirada"])
            info_formal = fp2.selectbox("Deseja nota fiscal?", ["Não", "Sim"])

            editando = st.session_state.editando_pedido_id
            b1, b2 = st.columns([3, 1])
            if b1.button("💾 Salvar alterações" if editando else "🚀 Enviar pedido", type="primary"):
                if exige_dados():
                    seg_janela = int(geral["janela_alteracao_min"]) * 60
                    if editando and pedido_dentro_da_janela(editando, seg_janela) == 0:
                        st.session_state.ver_pedido_id = editando
                        st.session_state.editando_pedido_id = None
                        st.session_state.carrinho_atual = []
                        flash("O prazo para alterar acabou. Seu pedido original foi mantido.", "warning")
                        st.rerun()
                    antigos = []
                    if editando:
                        ant = df_query("SELECT itens_json FROM pedidos WHERE id = ?", (editando,))
                        antigos = json.loads(ant.iloc[0]["itens_json"] or "[]") if not ant.empty else []
                    problemas = validar_estoque(st.session_state.carrinho_atual, antigos)
                    if problemas:
                        st.error("Ops! Alguns itens acabaram enquanto você montava o pedido:\n\n- " + "\n- ".join(problemas)
                                 + "\n\nRemova ou ajuste esses itens e tente de novo.")
                    else:
                        linhas = [f"{it['item_principal']}" + (f" ({it['detalhes']})" if it.get("detalhes") else "") + f" - {moeda(it['preco'])}"
                                  for it in st.session_state.carrinho_atual]
                        itens_salvar = [dict(it) for it in st.session_state.carrinho_atual]
                        if editando:
                            atualizar_pedido(editando, nome_cliente.strip(), so_digitos(telefone_cliente), horario_retirada,
                                             " | ".join(linhas), total_geral, forma_pagamento, info_formal, itens_salvar, antigos)
                            pid, titulo = editando, f"✏️ *PEDIDO #{editando} ALTERADO*"
                        else:
                            pid = salvar_pedido(date.today(), nome_cliente.strip(), so_digitos(telefone_cliente), horario_retirada,
                                                " | ".join(linhas), total_geral, forma_pagamento, info_formal, itens_salvar)
                            titulo = f"*NOVO PEDIDO #{pid}*"
                        texto_wa = (f"{titulo}\nCliente: {nome_cliente}\nTelefone: {so_digitos(telefone_cliente)}\nRetirada: {horario_retirada}\n\n"
                                    + "\n".join(f"• {l}" for l in linhas)
                                    + f"\n\nPagamento: {forma_pagamento}\n*Total: {moeda(total_geral)}*")
                        enviado = notificar_dono(texto_wa, geral)
                        st.session_state.wa_info = {"pid": pid, "ok": enviado,
                                                    "link": link_whatsapp(geral["whatsapp"], texto_wa)}
                        st.session_state.ultimo_pedido_id = pid
                        st.session_state.ver_pedido_id = pid
                        st.session_state.editando_pedido_id = None
                        st.session_state.carrinho_atual = []
                        st.rerun()
            if b2.button("🗑️ Esvaziar"):
                st.session_state.carrinho_atual = []
                st.rerun()

# ==========================================
# ACESSO ADMINISTRATIVO
# ==========================================
st.markdown("<br><br>", unsafe_allow_html=True)
st.markdown("---")
if not st.session_state.modo_admin:
    with st.expander("🔐 Acesso Administrativo (donos)"):
        senha_digitada = st.text_input("Senha:", type="password", key="adm_pass_input")
        if st.button("🔑 Entrar no Painel"):
            if senha_digitada == senha_admin():
                st.session_state.modo_admin = True
                st.rerun()
            else:
                st.error("Senha incorreta!")

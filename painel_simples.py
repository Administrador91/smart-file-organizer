"""Smart File Organizer V3.2 - painel de uso diario.

O motor de organizacao, os backups e a restauracao permanecem no
organizar_downloads.py. O painel de testes continua no modo avancado.
"""

import csv
import os
import threading
import tkinter as tk
from collections import defaultdict
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from queue import Queue, Empty
from tkinter import ttk, filedialog, messagebox

import organizar_downloads as motor
from leitura_segura import analisar_somente_leitura

BG = "#0f172a"
PAINEL = "#172338"
TEXTO = "#f1f5f9"
SECUNDARIO = "#94a3b8"
DESTAQUE = "#38bdf8"


def preparar_organizacao():
    """Notebooks genericos vao para Aulas; codigos avulsos ficam desmarcados."""
    itens, ignorados, erros = motor.previa("assunto", incluir_extras=True)
    ajustados = []
    for item in itens:
        ext = Path(item.nome).suffix.casefold()
        if ext == ".ipynb" and motor.sugerir_assunto(item.nome) is None:
            item = replace(
                item, categoria=motor.destino_assunto(item.nome, "Programacao", "Aulas")
            )
        ajustados.append(item)
    return ajustados, ignorados, erros


def selecao_inicial(itens, modo, incluir_codigo=False):
    selecionados = []
    total = 0
    for item in itens:
        ext = Path(item.nome).suffix.casefold()
        if not incluir_codigo and modo == "assunto" and ext in motor.EXTRAS["Programacao"] and ext != ".ipynb":
            continue  # So mover codigos de projeto se o usuario marcar.
        if len(selecionados) >= motor.MAX_ARQUIVOS:
            break
        if total + item.tamanho > motor.MAX_BYTES:
            continue
        selecionados.append(item)
        total += item.tamanho
    return selecionados


def sessoes_reais():
    return motor.sessoes_validas("organizar") + motor.sessoes_validas("quarentena")


def arquivos_restauraveis():
    itens, erros = [], []
    for sessao in sessoes_reais():
        try:
            for nome, categoria, tamanho in motor.listar_restauraveis(sessao):
                itens.append((sessao, nome, categoria, tamanho))
        except Exception as erro:
            erros.append(f"{sessao.name}: {erro}")
    return itens, erros


def historico_real():
    registros, erros = [], []
    for sessao in sessoes_reais():
        try:
            with motor.bloquear_sessao(sessao), closing(motor.abrir_banco(sessao)) as conexao:
                for nome, estado, detalhe, data in conexao.execute(
                    "SELECT nome, estado, detalhe, data_hora_utc FROM historico ORDER BY id DESC"
                ):
                    registros.append((data, nome, estado, sessao.name, detalhe))
        except Exception as erro:
            erros.append(f"{sessao.name}: {erro}")
    registros.sort(key=lambda r: r[0] or "", reverse=True)
    return registros, erros


def analisar_grupos(resultado):
    arquivos = [dict(item) for item in resultado["arquivos"]]
    grupos = defaultdict(list)
    for item in arquivos:
        if item.get("hash") and item["status"] != "ERRO DE LEITURA":
            grupos[(item["tamanho"], item["hash"])].append(item)
    referencias = {}
    for chave, grupo in grupos.items():
        ref = [i for i in grupo if i["status"] != "DUPLICADO"]
        copias = [i for i in grupo if i["status"] == "DUPLICADO"]
        if len(ref) == 1 and copias:
            ref[0]["status"] = "REFERENCIA"
            referencias[chave] = ref[0]["nome"]
    return arquivos, referencias


def campo_csv(valor):
    texto = str(valor)
    if texto.startswith(("\t", "\r", "\n")) or texto.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + texto
    return texto


def salvar_relatorio(caminho, pasta, arquivos, referencias):
    with Path(caminho).open("x", encoding="utf-8-sig", newline="") as arquivo:
        escritor = csv.writer(arquivo, delimiter=";")
        escritor.writerow(["Arquivo relativo", "Caminho completo", "Categoria", "Tamanho (bytes)", "Status", "Referencia", "SHA-256"])
        for item in arquivos:
            nome = item["nome"]
            referencia = referencias.get((item["tamanho"], item.get("hash")))
            escritor.writerow([
                campo_csv(nome), campo_csv(pasta / nome), campo_csv(item["categoria"]),
                item["tamanho"], campo_csv(item["status"]),
                campo_csv(pasta / referencia) if referencia else "",
                campo_csv(item.get("hash") or ""),
            ])


class PainelSimples:
    def __init__(self):
        self.janela = tk.Tk()
        self.janela.title("Smart File Organizer - V3.2")
        self.janela.geometry("1080x680")
        self.janela.minsize(800, 530)
        self.janela.configure(bg=BG)
        self.janela.protocol("WM_DELETE_WINDOW", self.fechar)

        self.avancado = False
        self.ocupado = False
        self.fila = Queue()
        self.modo = ""
        self.linhas = {}
        self.selecionados = set()
        self.ultima_analise = None
        self.destino = None
        self.pasta_para_abrir = None
        self.acao_principal = None
        self.botoes = []

        estilo = ttk.Style(self.janela)
        estilo.theme_use("clam")
        estilo.configure("Treeview", background="#1e293b", fieldbackground="#1e293b",
                         foreground=TEXTO, rowheight=32, borderwidth=0)
        estilo.configure("Treeview.Heading", background="#334155", foreground=TEXTO,
                         font=("Segoe UI", 10, "bold"))
        estilo.map("Treeview", background=[("selected", "#315176")], foreground=[("selected", "#ffffff")])

        lateral = tk.Frame(self.janela, bg=PAINEL, width=230)
        lateral.pack(side="left", fill="y")
        lateral.pack_propagate(False)
        tk.Label(lateral, text="Smart File\nOrganizer", font=("Segoe UI", 20, "bold"),
                 bg=PAINEL, fg=TEXTO, justify="left").pack(anchor="w", padx=22, pady=(28, 28))

        for texto, comando in (
            ("Organizar Downloads", lambda: self.prever("assunto")),
            ("Analisar pasta", self.analisar),
            ("Separar duplicados", lambda: self.prever("quarentena")),
            ("Restaurar arquivos", self.prever_restauracao),
            ("Consultar histórico", self.exibir_historico),
            ("Exportar relatório", self.exportar),
        ):
            botao = tk.Button(lateral, text=texto, command=comando,
                             bg="#26354e", fg=TEXTO, activebackground="#37516f",
                             activeforeground="white", relief="flat", anchor="w",
                             font=("Segoe UI", 11), padx=12, pady=10, cursor="hand2",
                             disabledforeground="#64748b")
            botao.pack(fill="x", padx=14, pady=4)
            self.botoes.append(botao)

        sair = ttk.Button(lateral, text="Sair", command=self.fechar)
        sair.pack(side="bottom", fill="x", padx=16, pady=(6, 18))
        avancado = ttk.Button(lateral, text="Modo avançado", command=self.abrir_avancado)
        avancado.pack(side="bottom", fill="x", padx=16, pady=6)
        self.botoes.extend([sair, avancado])

        corpo = tk.Frame(self.janela, bg=BG)
        corpo.pack(side="left", fill="both", expand=True, padx=24, pady=24)
        self.titulo = tk.Label(corpo, text="Início", font=("Segoe UI", 22, "bold"),
                               fg=TEXTO, bg=BG, anchor="w", justify="left")
        self.titulo.pack(fill="x")
        self.resumo = tk.Label(corpo, text="Organize, analise ou restaure seus arquivos pelo menu lateral.",
                               font=("Segoe UI", 11), fg=DESTAQUE, bg=BG, anchor="w", justify="left",
                               wraplength=680)
        self.resumo.pack(fill="x", pady=(10, 5))
        self.subtitulo = tk.Label(corpo, text="A organizacao real atua apenas nos arquivos soltos de Downloads.",
                                  font=("Segoe UI", 10), fg=SECUNDARIO, bg=BG, anchor="w",
                                  justify="left", wraplength=680)
        self.subtitulo.pack(fill="x", pady=(0, 16))

        rodape = tk.Frame(corpo, bg=BG)
        rodape.pack(side="bottom", fill="x", pady=(12, 0))
        self.primario = ttk.Button(rodape, text="", command=self.executar_acao)
        self.abrir_pasta = ttk.Button(rodape, text="Abrir pasta", command=self.abrir_destino)
        self.marcar_todos = ttk.Button(rodape, text="Marcar todos", command=self.alternar_todos)

        self.progresso = ttk.Progressbar(corpo, mode="indeterminate")
        self.status = tk.Label(corpo, text="", bg=BG, fg=SECUNDARIO, anchor="w", justify="left")
        self.status.pack(side="bottom", fill="x", pady=(4, 0))

        quadro = tk.Frame(corpo, bg=BG)
        quadro.pack(fill="both", expand=True)
        self.tabela = ttk.Treeview(quadro, show="headings", selectmode="browse")
        self.tabela.tag_configure("duplicado", background="#49351e", foreground="#fde68a")
        self.tabela.tag_configure("referencia", background="#163a35", foreground="#bbf7d0")
        vertical = ttk.Scrollbar(quadro, orient="vertical", command=self.tabela.yview)
        horizontal = ttk.Scrollbar(quadro, orient="horizontal", command=self.tabela.xview)
        self.tabela.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.tabela.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        quadro.rowconfigure(0, weight=1)
        quadro.columnconfigure(0, weight=1)
        self.tabela.bind("<ButtonRelease-1>", self.alternar_linha)
        self.tabela.bind("<space>", self.alternar_linha_teclado)
        self.configurar_tabela([("nome", "Arquivos", 400), ("status", "Status", 180)])
        corpo.bind("<Configure>", lambda evento: (
            self.resumo.configure(wraplength=max(220, evento.width - 8)),
            self.subtitulo.configure(wraplength=max(220, evento.width - 8)),
        ))

    def fechar(self):
        if self.ocupado:
            messagebox.showinfo("Aguarde", "A operacao precisa terminar antes de fechar.", parent=self.janela)
            return
        self.janela.destroy()

    def abrir_avancado(self):
        if self.ocupado:
            return
        self.avancado = True
        self.janela.destroy()

    def configurar_tabela(self, colunas):
        self.linhas.clear()
        self.selecionados.clear()
        filhos = self.tabela.get_children()
        if filhos:
            self.tabela.delete(*filhos)
        self.tabela["columns"] = [c[0] for c in colunas]
        for chave, titulo, largura in colunas:
            self.tabela.heading(chave, text=titulo)
            self.tabela.column(chave, width=largura, anchor="w")

    def definir_pagina(self, titulo, resumo, subtitulo="", modo=""):
        self.modo = modo
        self.acao_principal = None
        self.pasta_para_abrir = None
        self.primario.pack_forget()
        self.abrir_pasta.pack_forget()
        self.marcar_todos.pack_forget()
        self.titulo.config(text=titulo)
        self.resumo.config(text=resumo)
        self.subtitulo.config(text=subtitulo)
        self.status.config(text="")

    def atualizar_botoes(self):
        estado = "disabled" if self.ocupado else "normal"
        for botao in self.botoes:
            botao.configure(state=estado)
        self.primario.configure(state="normal" if not self.ocupado and self.acao_principal and self.selecionados else "disabled")
        self.marcar_todos.configure(state=estado)
        self.abrir_pasta.configure(state=estado)

    def tarefa(self, funcao, callback, mensagem, erro_callback=None):
        if self.ocupado:
            return
        self.ocupado = True
        self.status.config(text=mensagem)
        self.progresso.pack(side="bottom", fill="x", pady=(6, 0))
        self.progresso.start(12)
        self.atualizar_botoes()

        def trabalhar():
            try:
                self.fila.put((True, funcao()))
            except Exception as erro:
                self.fila.put((False, str(erro)))

        def conferir():
            try:
                ok, resultado = self.fila.get_nowait()
            except Empty:
                self.janela.after(80, conferir)
                return
            self.ocupado = False
            self.progresso.stop()
            self.progresso.pack_forget()
            self.atualizar_botoes()
            if ok:
                callback(resultado)
            else:
                if erro_callback:
                    erro_callback()
                self.status.config(text="Operacao interrompida. Confira os dados e tente novamente.")
                messagebox.showerror("Smart File Organizer", resultado, parent=self.janela)

        try:
            threading.Thread(target=trabalhar, daemon=False).start()
        except RuntimeError as erro:
            self.fila.put((False, str(erro)))
        self.janela.after(80, conferir)

    def exigir_windows(self):
        if os.name != "nt":
            messagebox.showwarning("Downloads", "Movimentacao real limitada ao Windows.", parent=self.janela)
            return False
        return True

    def prever(self, modo):
        if not self.exigir_windows():
            return
        titulo = "Organizar Downloads" if modo == "assunto" else "Separar duplicados"
        self.definir_pagina(titulo, "Preparando a previa...", modo=modo)
        self.configurar_tabela([
            ("escolha", "Mover?", 65), ("arquivo", "Arquivo", 260),
            ("destino", "Pasta de destino", 250), ("tamanho", "Tamanho", 90),
            ("referencia", "Referencia preservada", 240)
        ])

        def preparar():
            resultado = preparar_organizacao() if modo == "assunto" else motor.previa("quarentena")
            return motor.destino_inicial(modo), resultado

        def apresentar(resultado):
            self.destino, (itens, ignorados, erros) = resultado
            iniciais = {i.nome for i in selecao_inicial(itens, modo)}
            for item in itens:
                escolhido = item.nome in iniciais
                linha = self.tabela.insert("", "end", values=(
                    "Sim" if escolhido else "Nao", item.nome, item.categoria,
                    motor.tamanho_legivel(item.tamanho), item.referencia or "-"
                ), tags=("duplicado",) if modo == "quarentena" else ())
                self.linhas[linha] = item
                if escolhido:
                    self.selecionados.add(linha)
            self.resumo.config(text=f"{len(itens)} candidatos | {ignorados} itens ignorados | {len(erros)} erros")
            nota = (
                "Arquivos comuns e notebooks selecionados. Clique na linha para incluir ou retirar. Codigos avulsos com possiveis dependencias ficam desmarcados."
                if modo == "assunto" else
                "Somente copias com SHA-256 identico. A referencia fica intacta. Clique na linha para retirar uma copia."
            )
            self.subtitulo.config(text=f"{nota}\nDestino: {self.destino}")
            self.acao_principal = self.confirmar_movimento
            self.primario.configure(text="Confirmar organizacao" if modo == "assunto" else "Confirmar quarentena")
            self.primario.pack(side="right")
            self.marcar_todos.pack(side="left")
            self.atualizar_selecao()
            if not itens:
                self.status.config(text="Nenhum arquivo elegivel. Subpastas e arquivos protegidos permanecem intactos.")
            if erros:
                messagebox.showwarning("Analise parcial", "\n".join(erros[:5]), parent=self.janela)

        self.tarefa(preparar, apresentar, "Analisando arquivos soltos de Downloads...")

    def alternar_linha(self, evento):
        if self.ocupado or not self.acao_principal or self.modo not in {"assunto", "quarentena", "restaurar"}:
            return
        linha = self.tabela.identify_row(evento.y)
        self.alternar(linha)

    def alternar_linha_teclado(self, evento):
        if not self.ocupado and self.acao_principal and self.modo in {"assunto", "quarentena", "restaurar"}:
            self.alternar(self.tabela.focus())
        return "break"

    def alternar(self, linha):
        if linha not in self.linhas:
            return
        if linha in self.selecionados:
            self.selecionados.remove(linha)
        else:
            self.selecionados.add(linha)
        self.tabela.set(linha, "escolha", "Sim" if linha in self.selecionados else "Nao")
        self.atualizar_selecao()

    def alternar_todos(self):
        if self.ocupado or not self.acao_principal or not self.linhas:
            return
        if self.modo == "restaurar":
            alvos = set(self.linhas)
        else:
            itens = selecao_inicial(self.linhas.values(), self.modo, incluir_codigo=True)
            nomes = {item.nome for item in itens}
            alvos = {linha for linha, item in self.linhas.items() if item.nome in nomes}
        if self.selecionados == alvos:
            self.selecionados.clear()
        else:
            self.selecionados = alvos
            if len(alvos) < len(self.linhas):
                messagebox.showinfo("Seleção por lote", "Marcados os arquivos que cabem no limite de 100 arquivos e 5 GB. Organize os restantes no próximo lote.", parent=self.janela)
        for linha in self.linhas:
            self.tabela.set(linha, "escolha", "Sim" if linha in self.selecionados else "Nao")
        self.atualizar_selecao()

    def tamanho_selecionado(self):
        if self.modo == "restaurar":
            return sum(self.linhas[linha][3] for linha in self.selecionados)
        return sum(self.linhas[linha].tamanho for linha in self.selecionados)

    def atualizar_selecao(self):
        if self.selecionados:
            self.status.config(text=f"{len(self.selecionados)} selecionados | {motor.tamanho_legivel(self.tamanho_selecionado())}")
        else:
            self.status.config(text="Nenhum selecionado.")
        if self.modo == "restaurar":
            alvos = set(self.linhas)
        else:
            nomes = {i.nome for i in selecao_inicial(self.linhas.values(), self.modo, incluir_codigo=True)}
            alvos = {linha for linha, item in self.linhas.items() if item.nome in nomes}
        self.marcar_todos.configure(text="Desmarcar todos" if alvos and self.selecionados == alvos else "Marcar lote")
        self.atualizar_botoes()

    def executar_acao(self):
        if not self.ocupado and self.acao_principal:
            self.acao_principal()

    def confirmar_movimento(self):
        if self.modo not in {"assunto", "quarentena"} or not self.selecionados or self.destino is None:
            return
        itens = [item for linha, item in self.linhas.items() if linha in self.selecionados]
        if len(itens) > motor.MAX_ARQUIVOS or sum(i.tamanho for i in itens) > motor.MAX_BYTES:
            messagebox.showwarning("Limite", "Escolha ate 100 arquivos e 5 GB por lote.", parent=self.janela)
            return
        codigo = any(Path(i.nome).suffix.casefold() in motor.EXTRAS["Programacao"] and Path(i.nome).suffix.casefold() != ".ipynb" for i in itens)
        aviso_codigo = "\nVoce marcou arquivos de codigo. Confirme que sao avulsos, sem dependencias de projetos." if codigo and self.modo == "assunto" else ""
        if not messagebox.askyesno(
            "Confirmar movimentacao real",
            f"Mover {len(itens)} arquivos selecionados ({motor.tamanho_legivel(sum(i.tamanho for i in itens))})?\n\n"
            f"Destino: {self.destino}\n\n"
            "O sistema criara ou verificara backups locais antes de mover. Nada sera excluido nem sobrescrito. "
            "Feche os arquivos em uso e mantenha backup externo dos dados importantes." + aviso_codigo,
            parent=self.janela
        ):
            return
        destino, modo = self.destino, self.modo
        self.ultima_analise = None
        self.acao_principal = None

        def concluir(resultado):
            qtd, falhas = resultado
            self.mostrar_resultado("Movimentacao concluida", qtd, falhas, destino, "movimentados")

        self.tarefa(lambda: motor.executar_plano(destino, itens, modo), concluir,
                    "Criando e verificando backups. Aguarde a movimentacao...",
                    erro_callback=lambda: self.definir_pagina("Verifique a sessao", "A movimentacao pode ter sido parcial.", "Use Consultar historico ou Restaurar arquivos."))

    def mostrar_resultado(self, titulo, qtd, falhas, pasta, verbo):
        self.definir_pagina(titulo if not falhas else "Operacao parcial",
                           f"{qtd} arquivos {verbo} | {len(falhas)} falhas",
                           f"Local: {pasta}\nOs backups locais permanecem preservados.")
        self.configurar_tabela([("resultado", "Ocorrencias", 680)])
        for falha in falhas:
            self.tabela.insert("", "end", values=(falha,))
        if not falhas:
            self.tabela.insert("", "end", values=(f"{qtd} arquivos {verbo}. Nenhum arquivo excluido permanentemente.",))
        self.pasta_para_abrir = pasta
        self.abrir_pasta.configure(text="Abrir pasta", state="normal")
        self.abrir_pasta.pack(side="right")
        self.atualizar_botoes()

    def abrir_destino(self):
        if self.ocupado or self.pasta_para_abrir is None:
            return
        try:
            pasta = self.pasta_para_abrir
            if pasta == motor.pasta_downloads():
                motor.pasta_downloads()
            else:
                motor.validar_sessao(pasta)
            os.startfile(str(pasta))
        except Exception as erro:
            messagebox.showerror("Abrir pasta", str(erro), parent=self.janela)

    def prever_restauracao(self):
        if not self.exigir_windows():
            return
        self.definir_pagina("Restaurar arquivos", "Consultando sessoes reais...", modo="restaurar")
        self.configurar_tabela([
            ("escolha", "Restaurar?", 85), ("arquivo", "Arquivo", 260),
            ("categoria", "Pasta atual", 220), ("tamanho", "Tamanho", 90),
            ("sessao", "Sessao", 260)
        ])

        def apresentar(resultado):
            itens, erros = resultado
            for sessao, nome, categoria, tamanho in itens:
                linha = self.tabela.insert("", "end", values=(
                    "Nao", nome, categoria, motor.tamanho_legivel(tamanho), sessao.name))
                self.linhas[linha] = (sessao, nome, categoria, tamanho)
            self.resumo.config(text=f"{len(itens)} arquivos com movimentacao concluida")
            self.subtitulo.config(text="Clique nos arquivos que deseja devolver a Downloads. Nenhum e marcado automaticamente.")
            self.acao_principal = self.confirmar_restauracao
            self.primario.configure(text="Restaurar selecionados")
            self.primario.pack(side="right")
            self.marcar_todos.pack(side="left")
            self.atualizar_selecao()
            if erros:
                messagebox.showwarning("Sessoes nao consultadas", "\n".join(erros[:5]), parent=self.janela)

        self.tarefa(arquivos_restauraveis, apresentar, "Lendo historicos e verificando sessoes...")

    def confirmar_restauracao(self):
        if self.modo != "restaurar" or not self.selecionados:
            return
        grupos = defaultdict(list)
        for linha, (sessao, nome, _, _) in self.linhas.items():
            if linha in self.selecionados:
                grupos[sessao].append(nome)
        total = sum(map(len, grupos.values()))
        if not messagebox.askyesno(
            "Confirmar restauracao",
            f"Devolver {total} arquivos selecionados a Downloads?\n\n"
            "Arquivos existentes nao serao sobrescritos. Os backups permanecem.",
            parent=self.janela
        ):
            return

        def restaurar():
            raiz = motor.pasta_downloads()
            concluidos, falhas = 0, []
            for sessao, nomes in grupos.items():
                try:
                    qtd, erros = motor.restaurar(sessao, nomes)
                    concluidos += qtd
                    falhas.extend(erros)
                except Exception as erro:
                    falhas.append(f"{sessao.name}: {erro}")
            return concluidos, falhas, raiz

        self.ultima_analise = None
        self.acao_principal = None
        self.tarefa(restaurar, lambda r: self.mostrar_resultado("Restauracao concluida", r[0], r[1], r[2], "restaurados"),
                    "Verificando backups e restaurando arquivos...")

    def analisar(self):
        escolhida = filedialog.askdirectory(parent=self.janela, title="Analisar pasta (somente leitura)", mustexist=True)
        if not escolhida:
            return
        pasta = Path(escolhida).absolute()
        self.ultima_analise = None
        self.definir_pagina("Analisar pasta", "Analisando somente leitura...", str(pasta))
        self.configurar_tabela([
            ("arquivo", "Arquivo", 290), ("categoria", "Categoria", 130),
            ("tamanho", "Tamanho", 95), ("status", "Status", 220)
        ])

        def apresentar(resultado):
            arquivos, referencias = analisar_grupos(resultado)
            self.ultima_analise = (pasta, arquivos, referencias)
            ordem = {"DUPLICADO": 0, "REFERENCIA": 1}
            mostra = sorted(arquivos, key=lambda item: (ordem.get(item["status"], 2), item["nome"].casefold()))
            for item in mostra[:5000]:
                tag = "duplicado" if item["status"] == "DUPLICADO" else "referencia" if item["status"] == "REFERENCIA" else ""
                self.tabela.insert("", "end", values=(item["nome"], item["categoria"],
                    motor.tamanho_legivel(item["tamanho"]), item["status"]), tags=(tag,) if tag else ())
            self.resumo.config(text=f"{len(arquivos)} arquivos | {resultado['duplicados']} copias | {resultado['ignorados']} ignorados | {len(resultado['erros'])} erros")
            self.subtitulo.config(text=f"{pasta}\nSomente leitura. Use Exportar relatorio para salvar a analise completa.")
            self.status.config(text=f"Exibindo {min(len(arquivos), 5000)} de {len(arquivos)} arquivos. Nenhuma movimentacao realizada.")
            if resultado["erros"]:
                messagebox.showwarning("Analise parcial", "\n".join(resultado["erros"][:5]), parent=self.janela)

        self.tarefa(lambda: analisar_somente_leitura(pasta), apresentar, "Lendo nomes, tamanhos e SHA-256...")

    def exportar(self):
        if self.ultima_analise is None:
            messagebox.showinfo("Exportar relatorio", "Primeiro clique em Analisar pasta.", parent=self.janela)
            return
        pasta, arquivos, referencias = self.ultima_analise
        if not messagebox.askyesno("Exportar relatorio", f"Exportar os {len(arquivos)} registros da analise de {pasta}?\n\nO CSV inclui caminhos completos e hashes; guarde-o de forma privada.", parent=self.janela):
            return
        nome = filedialog.asksaveasfilename(parent=self.janela, initialfile="analise_arquivos.csv",
                                           defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not nome:
            return
        if Path(nome).suffix.lower() != ".csv":
            messagebox.showwarning("Exportar", "Escolha um arquivo .csv.", parent=self.janela)
            return
        try:
            salvar_relatorio(nome, pasta, arquivos, referencias)
        except FileExistsError:
            messagebox.showwarning("Exportar", "O arquivo ja existe. Escolha outro nome; nada foi sobrescrito.", parent=self.janela)
        except Exception as erro:
            messagebox.showerror("Exportar", f"{erro}\nO novo CSV pode estar incompleto.", parent=self.janela)
        else:
            messagebox.showinfo("Exportar relatorio", f"Relatorio salvo:\n{nome}", parent=self.janela)

    def exibir_historico(self):
        self.definir_pagina("Historico real", "Consultando os registros de Downloads...")
        self.configurar_tabela([
            ("data", "Data UTC", 150), ("arquivo", "Arquivo", 250),
            ("estado", "Estado", 170), ("sessao", "Sessao", 250), ("detalhe", "Detalhe", 260)
        ])

        def apresentar(resultado):
            registros, erros = resultado
            for registro in registros[:5000]:
                self.tabela.insert("", "end", values=registro)
            self.resumo.config(text=f"{len(registros)} registros de operacoes reais | {len(erros)} sessoes com falha de consulta")
            self.subtitulo.config(text="Registros SQLite de organizacao, quarentena e restauracao; datas em UTC.")
            self.status.config(text=f"Exibindo {min(len(registros), 5000)} registros mais recentes.")
            if erros:
                messagebox.showwarning("Historico parcial", "\n".join(erros[:5]), parent=self.janela)

        self.tarefa(historico_real, apresentar, "Consultando bancos de dados das sessoes...")


def iniciar_painel():
    painel = PainelSimples()
    painel.janela.mainloop()
    return painel.avancado


if __name__ == "__main__":
    iniciar_painel()

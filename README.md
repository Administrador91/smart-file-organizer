# Smart File Organizer

**Organização controlada de arquivos, identificação de duplicados e histórico de movimentações.**  
Projeto de automação desktop desenvolvido em Python, com interface Tkinter e persistência local em SQLite.

Versão: **3.2 — edição de portfólio**.

## O problema

Uma pasta de Downloads pode acumular documentos, materiais de estudo, imagens, instaladores e cópias repetidas. O Smart File Organizer transforma a revisão manual em um fluxo com prévia, classificação, confirmação e registro das movimentações, sem exclusão permanente pelo aplicativo.

## Funcionalidades

| Recurso | Descrição |
|---|---|
| Organizar Downloads | Sugere destinos por assunto e extensão para arquivos soltos. Mostra a prévia e permite revisar a seleção antes de mover. |
| Analisar pasta | Inspeciona uma pasta permitida e suas subpastas, em modo somente leitura. |
| Separar duplicados | Identifica cópias de conteúdo igual entre arquivos soltos de Downloads e permite movê-las para quarentena, mantendo uma referência. |
| Restaurar arquivos | Consulta operações concluídas e permite devolver arquivos selecionados à origem, sem sobrescrever destinos existentes. |
| Consultar histórico | Exibe estados das operações registrados em SQLite, com data em UTC. |
| Exportar relatório | Gera CSV com nome, caminho, categoria, tamanho, status e, quando disponíveis, hash e referência. |
| Modo avançado | Preserva ferramentas de laboratório: análise, filtros, detalhes de arquivos, simulação de quarentena e operações sobre amostras fictícias. |

## Tecnologias

- **Python:** lógica de classificação, manipulação de arquivos e automação.
- **Tkinter / ttk:** interface desktop com seis ações principais.
- **SQLite:** histórico persistente e rastreamento de estados.
- **SHA-256:** comparação de conteúdo e verificação dos backups.
- **pathlib, os, stat:** inspeção de arquivos e validação de caminhos.
- **threading e Queue:** execução das operações em segundo plano no painel principal.
- **CSV:** relatórios compatíveis com ferramentas de análise, como Excel.
- **unittest:** testes automatizados com amostras isoladas.

O projeto utiliza a biblioteca padrão do Python; não requer instalação de pacotes com pip. A instalação do Python deve incluir Tcl/Tk.

## Como funciona

```text
Pasta selecionada ──► análise somente leitura ──► resultado / CSV

Downloads ──► prévia de arquivos elegíveis ──► confirmação
                                             │
                             verificar conteúdo e backup
                                             │
                                  organização ou quarentena
                                             │
                                    histórico SQLite
                                             │
                                restauração sob confirmação
```

A análise de duplicidade agrupa arquivos pelo tamanho. Somente grupos com o mesmo tamanho precisam ser lidos para calcular o SHA-256. Arquivos com hash igual são agrupados, e uma referência é preservada; isso não determina qual arquivo foi criado primeiro.

As sugestões de assunto usam regras de palavras no nome e a extensão do arquivo, e não inteligência artificial nem leitura semântica de documentos. A classificação pode ser revisada antes da movimentação.

## Instalação e demonstração

Ambiente-alvo: **Windows**, com Python 3.10 ou superior e Tkinter disponível. O aplicativo original foi executado no Windows com a versão do Python disponível no ambiente de desenvolvimento.

1. Baixe ou clone o repositório e entre na pasta do projeto pelo terminal.
2. Confira a instalação:

   ```powershell
   python --version
   python -m tkinter
   ```

   Feche a janela de teste do Tkinter.

3. Em uma cópia nova do projeto, gere os arquivos de demonstração:

   ```powershell
   python preparar_demo.py
   ```

   Esse comando cria cinco amostras fictícias na pasta `arquivos_teste` e inicializa o banco local de testes. Ele se recusa a sobrescrever dados de uma instalação existente.

4. Abra a interface:

   ```powershell
   python interface.py
   ```

5. Clique em **Analisar pasta** e escolha a pasta `arquivos_teste`. O resultado esperado é cinco arquivos analisados e uma cópia duplicada. A função Exportar relatório permite salvar um CSV em um novo local.

Para testar movimentação e restauração com arquivos fictícios, sem tocar em Downloads, execute:

```powershell
python homologacao.py
```

Confirme as operações fictícias com `S` quando solicitado. Cada execução cria uma sessão de homologação separada dentro do projeto. Para utilizar a interface anterior, clique em **Modo avançado** ou execute `python interface.py --avancado`. As ações de laboratório devem ser usadas apenas com amostras fictícias.

> **Importante:** o botão Organizar Downloads atua na pasta real `Downloads` do usuário no Windows. Para uma primeira demonstração, use Analisar pasta → arquivos_teste ou a homologação isolada. Não execute uma movimentação real sem revisar os arquivos e manter uma cópia de segurança externa.

## Segurança operacional e limitações

- A análise de uma pasta selecionada não movimenta nem exclui arquivos.
- A movimentação real da versão 3.2 se restringe aos arquivos soltos em `Path.home() / "Downloads"`, com limitação a Windows. Downloads redirecionado para outro caminho não é localizado automaticamente.
- Subpastas existentes, arquivos protegidos, links, arquivos offline, metadados do sistema e arquivos recentemente modificados/criados são filtrados conforme as regras do motor.
- Arquivos de código potencialmente associados a projetos ficam desmarcados por padrão; notebooks e instaladores podem ser sugeridos. Revise a seleção.
- A quarentena real separa apenas cópias elegíveis entre os arquivos soltos e não percorre subpastas. A análise recursiva pode, portanto, encontrar mais duplicados que a prévia de quarentena.
- Antes da movimentação real, há confirmação, revalidação do conteúdo, criação ou reutilização de backup local verificado e registro em SQLite. O motor limita cada lote a 100 arquivos e 5 GB.
- Os arquivos são movidos para sessões `SFO_Organizados_*` ou `SFO_Quarentena_*`. O diretório interno `.sfo_controle` mantém os backups e dados de controle necessários à restauração. **Não o exclua nem altere manualmente.**
- A restauração não sobrescreve um arquivo existente. Conflitos e alterações desde a análise podem impedir a operação; consulte o histórico e faça uma revisão manual.
- Quarentena não significa exclusão. O tamanho lógico das cópias é uma estimativa; como os backups locais são preservados, não há garantia de espaço em disco recuperado.
- A ferramenta procura reduzir riscos, mas não substitui backups externos nem foi auditada para uso crítico ou corporativo.
- A interface exibe até 5.000 itens na análise e até 5.000 eventos recentes do histórico. A exportação CSV contempla toda a última análise.
- A nomenclatura das categorias foi generalizada para a edição pública. A versão de uso pessoal pode conter regras específicas de assunto.

## Estrutura do projeto

```text
smart-file-organizer/
├── interface.py           # Entrada principal e painel avançado
├── painel_simples.py      # Painel V3.2, prévias, relatórios e histórico real
├── organizar_downloads.py# Motor de organização real e restauração
├── leitura_segura.py      # Inspeção recursiva e comparação de conteúdo
├── banco.py               # Histórico do laboratório em SQLite
├── main.py                # Classificação e análise original
├── analise.py             # Análise do laboratório
├── acoes_gui.py           # Quarentena do laboratório
├── organizacao_gui.py     # Organização e reversão de amostras
├── recuperacao.py         # Restauração de amostras com histórico
├── operacoes.py           # Movimentações do laboratório
├── homologacao.py         # Homologação isolada com dados fictícios
├── preparar_demo.py       # Criação segura das amostras
├── tests/
│   └── test_sfo.py        # Testes automatizados
└── .gitignore             # Exclusão de dados locais e privados
```

Os módulos de linha de comando das versões anteriores foram mantidos para documentar a evolução do projeto; o ponto de entrada recomendado é `interface.py`.

## Validação

O desenvolvimento foi realizado de forma incremental, com execução de testes fictícios e avaliações manuais no Windows. Em uma validação local da versão original, o painel registrou:

| Indicador | Resultado observado |
|---|---:|
| Arquivos analisados | 297 |
| Cópias identificadas | 13 |
| Grupos de referência | 10 |
| Arquivos com movimentações concluídas disponíveis para restaurar | 77 |
| Eventos no histórico SQLite | 246 |
| Erros de leitura na análise | 0 |

Os números acima são um registro de validação, e não uma promessa de desempenho. Os dados pessoais, os relatórios e os bancos utilizados nessa validação não fazem parte do repositório.

Execute os testes independentes com:

```powershell
python -m unittest discover -s tests -v
```

A verificação do motor de movimentação com semântica de renomeação do Windows é ignorada automaticamente em outros sistemas. Os demais testes utilizam diretórios temporários e dados fictícios, não a pasta real de Downloads.

## Roadmap

- Evoluir a classificação de assuntos com regras configuráveis.
- Permitir revisar duplicados em subpastas com controles equivalentes aos do motor real.
- Aprimorar o painel de progresso e os filtros.
- Ampliar os testes de recuperação, conflitos e interrupções.

## Autor

**José Renato da Silva** — estudante de Análise e Desenvolvimento de Sistemas e pós-graduado em Business Intelligence.

Projeto de portfólio voltado a automação de processos, organização de informações e desenvolvimento de software.

- [LinkedIn](https://www.linkedin.com/in/jose-renato-da-silva/)
- [GitHub](https://github.com/Administrador91)

A licença de uso e redistribuição ainda não foi definida pelo autor.

# AutoFinance AI — Cobrança, DANFEs & Backups com Criptografia Pós-Quântica

![Python](https://img.shields.io/badge/Python-3.12%20%7C%203.14-3776AB?style=for-the-badge&logo=python&logoColor=white)
![CustomTkinter](https://img.shields.io/badge/GUI-CustomTkinter-blue?style=for-the-badge)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?style=for-the-badge&logo=sqlite&logoColor=white)
![Zstandard](https://img.shields.io/badge/Backup-Zstandard%20Level%2010-black?style=for-the-badge)
![LLM Local](https://img.shields.io/badge/LLM-Qwen%202.5%20(1GB%20%7C%203GB%20%7C%205GB)-orange?style=for-the-badge)
[![Portfólio](https://img.shields.io/badge/Portfólio-renan--xavier.vercel.app-000000?style=for-the-badge&logo=vercel&logoColor=white)](https://renan-xavier.vercel.app)

**Autor:** Renan Santa Rosa Xavier — RM566997 | 🌐 **Portfólio:** [renan-xavier.vercel.app](https://renan-xavier.vercel.app)  
**Instituição:** FIAP — Análise e Desenvolvimento de Sistemas

---

## 📌 A Dor do Negócio & O Problema Real

No departamento financeiro de médias e grandes empresas, duas rotinas consomem centenas de horas operacionais e são fontes constantes de prejuízo por erro humano ou fraude:

1. **Cobrança Ativa sem Auditoria Física:** Disparar cobranças com base apenas em planilhas sem cruzar centavo por centavo com a DANFE emitida pelo robô gerador pode causar cobranças indevidas, contestações de clientes e protestos ilegais.
2. **Despesas de Serviços Tomados Descentralizadas:** Notas fiscais enviadas por fornecedores via e-mail se perdem em caixas de entrada pessoais, geram multas por atraso de pagamento e dificultam a análise em tempo real no Power BI ("Raio-X de Custos").

O **AutoFinance AI** resolve esses dois gargalos executando a esteira completa na própria máquina local:
* Lê a planilha de empresas a serem cobradas.
* Consulta se a DANFE já está gerada ou solicita a emissão ao robô gerador.
* Trava determinística: cruza CNPJ e Valor do PDF/XML com a planilha antes de qualquer disparo.
* Monitora e-mails recebidos, extrai dados de despesas via LLM local embarcada (sem vazar dados para a nuvem) e alimenta o Power BI.
* Sistema de resiliência extrema: motor de backup de 2 em 2 e 10 em 10 com compressão Zstandard, cifragem híbrida pós-quântica (**X25519 + ML-KEM-768 + AES-256-GCM**), assinatura **ML-DSA-65** (FIPS 204), recuperação de emergência via **Shamir's Secret Sharing** e fallback automático anti-corrupção.

---

## 💡 Pergunta Estratégica: O Gemini Tarefas + Google Drive faria melhor?

> *"O Gemini Tarefas, trabalhando com o Google Drive, faria melhor e automático o que estou querendo projetar?"*

### Análise Comparativa de Engenharia e Arquitetura:

| Critério | Gemini Workspace + Google Drive (Nuvem) | AutoFinance AI com LLM Local (On-Premise / Desktop) |
| :--- | :--- | :--- |
| **Privacidade & LGPD / Sigilo Bancário** | ⚠️ Envia notas fiscais com CNPJ, valores e dados bancários de clientes para servidores públicos em nuvem. | ✅ **100% Local (Soberania de Dados).** Nenhum dado financeiro ou nota fiscal sai da sua máquina ou GPU. |
| **Integração com Robôs Locais de DANFE** | ❌ Não consegue conversar diretamente via socket/portas locais com robôs emissores de NF instalados no Windows da empresa. | ✅ **Adapter Nativo.** Interage diretamente com o bot gerador, pastas compartilhadas e arquivos físicos. |
| **Validação Determinística de Centavos** | ⚠️ LLMs em nuvem estão sujeitas a "alucinações" em números complexos, o que é inaceitável em conciliação fiscal. | ✅ **Trava Determinística.** Código Python com regex e parsing XML/PDF cruza centavo por centavo antes do e-mail. |
| **Custo Recorrente e Limites de Cota** | ❌ Cobrança mensal por usuário ou por tokens consumidos (APIs pagas em dólar com risco de rate limit). | ✅ **Custo Zero de Inferência.** Roda em GPU local (≤ 5GB VRAM) com modelos quantizados GGUF de alta velocidade. |
| **Resiliência e Recuperação Anti-Corrupção** | ⚠️ Depende da lixeira do Google Drive e sincronização de internet. | ✅ **Motor Redundante Integrado.** Backup de 2 em 2 e 10 em 10 em Zstandard (`.zst`) com hash SHA-256 e Reset automático. |

**Conclusão do Arquiteto:** O Gemini no Drive é excelente para produtividade pessoal em nuvem (resumir reuniões, rascunhos de e-mail). Para **automação fiscal, conciliação de pagamentos e cobrança corporativa**, a arquitetura local com LLM embarcada e bancos WAL isolados é **significativamente superior em segurança, conformidade legal, estabilidade e custo**.

---

## 🏛️ Arquitetura da Solução

```mermaid
flowchart TD
    subgraph UI ["Interface Gráfica Desktop (CustomTkinter)"]
        Painel["Painel de Controle & Logs em Tempo Real"]
        SeletorLLM["Seletor de VRAM (1GB / 3GB / 5GB)"]
        Botoes["Iniciar | Pausar | Reset de Emergência"]
    end

    subgraph Core ["Núcleo de Automação & IA (ThreadPoolExecutor + GPU Mutex)"]
        LLM["LLM Manager (Qwen 2.5 GGUF)\n(Mutex Global de GPU: Max 1 Inferência)"]
        BotAdapter["DanfeBotAdapter\n(Consulta/Gera DANFE PDF + XML)"]
        Validator["DocumentValidator\n(Trava Determinística: CNPJ + Valor)"]
        Outbound["OutboundBillingProcessor\n(Fila de Cobrança + SMTP + Backup)"]
        Inbound["InboundExpensesProcessor\n(Monitor IMAP + Extração IA de Despesas)"]
    end

    subgraph Data ["Isolamento Triplo de Dados (SQLite Modo WAL)"]
        DBCob[("operacional_cobranca.db\n(Fila, Status, Tentativas)")]
        DBDesp[("operacional_despesas.db\n(Notas Fiscais de Fornecedores)")]
        DBAnalitico[("analitico_bi_raiox.db\n(Fato Cobranças & Fato Despesas)")]
        PowerBI["Power BI / Planilhas BI (.xlsx)"]
    end

    subgraph Resilience ["Motor de Backup Redundante (Zstandard Level 10)"]
        Backup2["backup_curto_2.zst\n(A cada 2 envios + SHA-256)"]
        Backup10["backup_longo_10.zst\n(A cada 10 envios + SHA-256)"]
        ResetEngine["Reset de Emergência\n(Integrity Check + Fallback Automático)"]
    end

    UI --> Core
    Outbound --> BotAdapter & Validator & DBCob
    Inbound --> LLM & DBDesp
    DBCob & DBDesp --> DBAnalitico
    DBAnalitico --> PowerBI
    Outbound --> Backup2 & Backup10
    Botoes --> ResetEngine
    ResetEngine -. Fallback em Corrupção .-> Backup10
```

---

## 🗂️ Estrutura de Diretórios

```
projeto-de-automacao/
├── .env.example               # Exemplo de configuração e credenciais
├── .gitignore                 # Filtro de arquivos binários, modelos e bancos
├── requirements.txt           # Dependências do projeto
├── README.md                  # Documentação completa de engenharia
├── main.py                    # GUI CustomTkinter + Thread Controller Concorrente
├── seed_test_data.py          # Gerador de dados de teste (planilha e amostras)
├── test_automation_system.py  # Bateria de testes de integridade e fallback
├── config/
│   └── settings.py            # Configurações de VRAM, diretórios e perfis LLM
├── core/
│   ├── llm_manager.py         # Seletor 1GB/3GB/5GB, download em % e Mutex de GPU
│   ├── danfe_bot_adapter.py   # Interface com o robô gerador de DANFE
│   ├── validator.py           # Trava determinística fiscal (Excel vs PDF/XML)
│   ├── outbound_billing.py    # Fila de cobrança ativa + SMTP + gatilhos
│   └── inbound_expenses.py    # Monitor IMAP + extração de notas recebidas
└── database/
    ├── db_manager.py          # Gestor dos 3 bancos SQLite isolados (Modo WAL)
    └── backup_engine.py       # Motor Zstandard level 10 + Fallback automático
```

---

## 🧠 Perfis de LLM Embarcada Suportados (GPU ≤ 5GB VRAM)

O sistema foi dimensionado para rodar em placas de vídeo de entrada e intermediárias (RTX 3050, 3060, 4050, 4060 ou equivalentes):

1. **Perfil 1GB VRAM (Ultra Leve):** `Qwen/Qwen2.5-1.5B-Instruct-GGUF` (`qwen2.5-1.5b-instruct-q4_k_m.gguf`). Ideal para máquinas sem GPU dedicada ou notebooks.
2. **Perfil 3GB VRAM (Equilibrado):** `Qwen/Qwen2.5-3B-Instruct-GGUF` (`qwen2.5-3b-instruct-q4_k_m.gguf`). Excelente equilíbrio entre velocidade de extração e consumo de memória.
3. **Perfil 5GB VRAM (Precisão Máxima):** `Qwen/Qwen2.5-7B-Instruct-GGUF` (`qwen2.5-7b-instruct-q4_k_m.gguf`). Máxima precisão na leitura de notas fiscais complexas de serviços tomados sem exceder o teto de 5GB de VRAM (`n_ctx=2048`).

---

## 🚀 Como Executar

### 1. Instalar as Dependências
```bash
pip install -r requirements.txt
```

### 2. Gerar Dados de Amostra para Teste
```bash
python seed_test_data.py
```

### 3. Iniciar a Aplicação com Interface Gráfica
```bash
python main.py
```

### 4. Execução Headless (via Terminal / CLI)
Para servidores ou rotinas agendadas sem interface gráfica:
```bash
python main.py --cli
```

---

## 🛡️ Validação Automatizada de Resiliência & Fallback

O sistema possui uma suíte de testes unitários e de integração que comprova o isolamento dos bancos e o mecanismo de auto-cura:

```bash
python -m unittest test_automation_system.py -v
```

### Cenário de Teste Crítico (Simulação de Corrupção):
1. O sistema gera os backups de 2 em 2 (`backup_curto_2.zst`) e de 10 em 10 (`backup_longo_10.zst`).
2. O teste corrompe intencionalmente os bytes do backup curto.
3. Ao acionar o **Reset de Emergência**, o motor detecta a quebra do hash SHA-256 e da assinatura Zstandard, descarta o arquivo danificado e executa o **Fallback Automático para o backup longo de 10 em 10**, restaurando os bancos com integridade total (`PRAGMA integrity_check = ok`).

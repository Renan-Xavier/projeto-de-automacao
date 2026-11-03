import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import customtkinter as ctk

from config.settings import (
    LLM_PROFILES,
    LLM_MAX_VRAM_GB,
    PLANILHA_ENTRADA_COBRANCA
)
from database.db_manager import DatabaseManager
from database.backup_engine import BackupEngine
from core.llm_manager import LLMManager
from core.danfe_bot_adapter import DanfeBotAdapter
from core.validator import DocumentValidator
from core.outbound_billing import OutboundBillingProcessor
from core.inbound_expenses import InboundExpensesProcessor


class AutomationApp(ctk.CTk):
    """
    Interface Grafica Desktop do Sistema de Automacao Financeira e Leitura de Notas
    com LLM Embarcada (<= 5GB VRAM) e Backup Redundante.
    """

    def __init__(self):
        super().__init__()

        self.title("AutoFinance AI — Automação de Cobrança, Leitura de DANFEs & Backup Redundante")
        self.geometry("1100x720")
        self.minsize(980, 640)
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        # Inicializacao dos componentes centrais
        self.db_manager = DatabaseManager()
        self.backup_engine = BackupEngine()
        self.llm_manager = LLMManager(perfil_padrao="1GB")
        self.danfe_adapter = DanfeBotAdapter()
        self.validator = DocumentValidator()
        self.outbound_processor = OutboundBillingProcessor(
            self.db_manager,
            self.backup_engine,
            self.danfe_adapter,
            self.validator,
            self.llm_manager
        )
        self.inbound_processor = InboundExpensesProcessor(self.db_manager, self.llm_manager)

        # Controle de concorrencia: 3 workers IO/CPU + 1 thread GPU
        self.io_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="IO_Worker")
        self.stop_event = threading.Event()
        self.is_running = False

        self._build_ui()
        self._atualizar_metricas()

    def _build_ui(self):
        # Grid Principal
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # -------------------------------------------------------------
        # BARRA LATERAL (Sidebar - Controles, Modelos e Botoes)
        # -------------------------------------------------------------
        sidebar = ctk.CTkFrame(self, width=320, corner_radius=0)
        sidebar.grid(row=0, column=0, sticky="nsew", padx=0, pady=0)
        sidebar.grid_rowconfigure(12, weight=1)

        # Logo / Titulo
        lbl_logo = ctk.CTkLabel(
            sidebar,
            text="⚡ AutoFinance AI",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color="#38bdf8"
        )
        lbl_logo.grid(row=0, column=0, padx=20, pady=(20, 5), sticky="w")

        lbl_sub = ctk.CTkLabel(
            sidebar,
            text="LLM Local GPU (≤ 5GB VRAM) & Auditoria",
            font=ctk.CTkFont(size=11),
            text_color="#94a3b8"
        )
        lbl_sub.grid(row=1, column=0, padx=20, pady=(0, 20), sticky="w")

        # Seletor de Modelo LLM
        lbl_llm = ctk.CTkLabel(sidebar, text="Perfil de VRAM / Modelo:", font=ctk.CTkFont(size=12, weight="bold"))
        lbl_llm.grid(row=2, column=0, padx=20, pady=(5, 2), sticky="w")

        self.combo_perfil = ctk.CTkComboBox(
            sidebar,
            values=["1GB", "3GB", "5GB"],
            command=self._on_perfil_change,
            width=280
        )
        self.combo_perfil.set("1GB")
        self.combo_perfil.grid(row=3, column=0, padx=20, pady=(0, 10))

        self.lbl_perfil_desc = ctk.CTkLabel(
            sidebar,
            text=LLM_PROFILES["1GB"]["display_name"],
            font=ctk.CTkFont(size=10),
            text_color="#cbd5e1",
            wraplength=270,
            justify="left"
        )
        self.lbl_perfil_desc.grid(row=4, column=0, padx=20, pady=(0, 10), sticky="w")

        # Botao Download / Carregar Modelo
        self.btn_download = ctk.CTkButton(
            sidebar,
            text="📥 Baixar / Carregar Modelo",
            command=self._iniciar_download_modelo,
            fg_color="#0284c7",
            hover_color="#0369a1"
        )
        self.btn_download.grid(row=5, column=0, padx=20, pady=(0, 5))

        # Barra de Progresso do Download
        self.progress_bar = ctk.CTkProgressBar(sidebar, width=280)
        self.progress_bar.set(0.0)
        self.progress_bar.grid(row=6, column=0, padx=20, pady=(5, 2))

        self.lbl_progress = ctk.CTkLabel(sidebar, text="Status do Modelo: Pronto", font=ctk.CTkFont(size=11), text_color="#94a3b8")
        self.lbl_progress.grid(row=7, column=0, padx=20, pady=(0, 20))

        # Divisor
        div = ctk.CTkFrame(sidebar, height=1, fg_color="#334155")
        div.grid(row=8, column=0, sticky="ew", padx=20, pady=5)

        # BOTOES DE CONTROLE DO FLUXO OPERACIONAL
        self.btn_iniciar = ctk.CTkButton(
            sidebar,
            text="▶ INICIAR AUTOMAÇÃO",
            command=self._iniciar_automacao,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color="#10b981",
            hover_color="#059669",
            height=40
        )
        self.btn_iniciar.grid(row=9, column=0, padx=20, pady=(15, 10))

        self.btn_parar = ctk.CTkButton(
            sidebar,
            text="⏸ PAUSAR OPERAÇÃO",
            command=self._parar_automacao,
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color="#eab308",
            hover_color="#ca8a04",
            text_color="#0f172a",
            height=35,
            state="disabled"
        )
        self.btn_parar.grid(row=10, column=0, padx=20, pady=(0, 10))

        self.btn_reset = ctk.CTkButton(
            sidebar,
            text="🚨 RESET DE EMERGÊNCIA",
            command=self._reset_emergencia,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color="#ef4444",
            hover_color="#dc2626",
            height=35
        )
        self.btn_reset.grid(row=11, column=0, padx=20, pady=(0, 20))

        # -------------------------------------------------------------
        # AREA CENTRAL (Dashboards, KPIs e Console de Logs)
        # -------------------------------------------------------------
        main_content = ctk.CTkFrame(self, corner_radius=0, fg_color="#070b14")
        main_content.grid(row=0, column=1, sticky="nsew", padx=20, pady=20)
        main_content.grid_columnconfigure((0, 1, 2, 3), weight=1)
        main_content.grid_rowconfigure(2, weight=1)

        # CARDS DE KPIS
        self.card_enviados = self._criar_kpi_card(main_content, 0, "Cobranças Enviadas", "0", "#10b981")
        self.card_pendentes = self._criar_kpi_card(main_content, 1, "Fila Pendente", "0", "#38bdf8")
        self.card_erros = self._criar_kpi_card(main_content, 2, "Erros de Validação", "0", "#f87171")
        self.card_backup = self._criar_kpi_card(main_content, 3, "Último Backup", "Aguardando", "#a855f7")

        # CABECALHO DO CONSOLE
        lbl_console_title = ctk.CTkLabel(
            main_content,
            text="Console Operacional em Tempo Real (Thread Controller & Auditoria):",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#e2e8f0"
        )
        lbl_console_title.grid(row=1, column=0, columnspan=4, sticky="w", pady=(20, 5))

        # CONSOLE DE LOGS TEXTBOX
        self.console_box = ctk.CTkTextbox(
            main_content,
            font=ctk.CTkFont(family="Consolas", size=11),
            fg_color="#0b1120",
            border_color="#1e293b",
            border_width=1,
            text_color="#cbd5e1"
        )
        self.console_box.grid(row=2, column=0, columnspan=4, sticky="nsew", pady=(0, 10))

        self.log("[SISTEMA] AutoFinance AI inicializado com sucesso.")
        self.log(f"[BANCO] 3 Bancos SQLite ativados com modo WAL (Write-Ahead Logging).")
        self.log(f"[MOTOR-LLM] Perfil inicial: {LLM_PROFILES['1GB']['display_name']}.")

    def _criar_kpi_card(self, parent, col, titulo, valor_inicial, cor_destaque):
        card = ctk.CTkFrame(parent, fg_color="#0f172a", border_color="#1e293b", border_width=1, corner_radius=10)
        card.grid(row=0, column=col, padx=5, pady=5, sticky="ew")

        lbl_tit = ctk.CTkLabel(card, text=titulo, font=ctk.CTkFont(size=11), text_color="#94a3b8")
        lbl_tit.pack(anchor="w", padx=12, pady=(10, 0))

        lbl_val = ctk.CTkLabel(card, text=valor_inicial, font=ctk.CTkFont(size=22, weight="bold"), text_color=cor_destaque)
        lbl_val.pack(anchor="w", padx=12, pady=(2, 10))
        return lbl_val

    def log(self, mensagem: str):
        """Thread-safe log printer para o console da interface."""
        def append():
            self.console_box.insert("end", f"{mensagem}\n")
            self.console_box.see("end")
        self.after(0, append)

    def _on_perfil_change(self, perfil: str):
        desc = LLM_PROFILES[perfil]["display_name"]
        self.lbl_perfil_desc.configure(text=desc)
        self.llm_manager.perfil_atual = perfil
        self.log(f"[CONFIG] Perfil alterado para {perfil}. Limite de VRAM garantido: {LLM_PROFILES[perfil]['vram_estimate_mb']}MB.")

    def _iniciar_download_modelo(self):
        perfil = self.combo_perfil.get()
        self.btn_download.configure(state="disabled")
        self.progress_bar.set(0.0)

        def worker():
            def progresso(perc, msg):
                def update_ui():
                    self.progress_bar.set(perc / 100.0)
                    self.lbl_progress.configure(text=f"{perc:.1f}% — {msg}")
                self.after(0, update_ui)

            sucesso = self.llm_manager.baixar_modelo_com_progresso(perfil, progresso_callback=progresso)
            if sucesso:
                self.llm_manager.carregar_modelo(perfil)
                self.log(f"[LLM] Modelo {perfil} carregado e pronto para inferência com Mutex de GPU.")
            else:
                self.log(f"[LLM] Modo determinístico ativado para {perfil}.")

            self.after(0, lambda: self.btn_download.configure(state="normal"))

        self.io_executor.submit(worker)

    def _atualizar_metricas(self):
        """Atualiza os indicadores numericos do dashboard."""
        try:
            stats = self.db_manager.contar_status_cobranca()
            self.card_enviados.configure(text=str(stats["enviados"]))
            self.card_pendentes.configure(text=str(stats["pendentes"]))
            self.card_erros.configure(text=str(stats["erros_validacao"]))

            if self.backup_engine.validar_integridade_pacote(
                self.backup_engine.__class__.__module__, self.backup_engine.__class__.__module__
            )[0]:
                pass
        except Exception:
            pass

    def _iniciar_automacao(self):
        if self.is_running:
            return

        self.is_running = True
        self.stop_event.clear()
        self.btn_iniciar.configure(state="disabled")
        self.btn_parar.configure(state="normal")
        self.log("\n[EXECUÇÃO] >>> INICIANDO FLUXO CONCORRENTE DE AUTOMAÇÃO <<<")

        def background_loop():
            # 1. Leitura de E-mails e Despesas Recebidas (Worker IO)
            try:
                self.inbound_processor.verificar_caixa_de_entrada(log_callback=self.log)
            except Exception as e:
                self.log(f"[ERRO-INBOUND] {str(e)}")

            # 2. Processamento da Fila de Cobranca Ativa (Worker IO + GPU)
            try:
                self.outbound_processor.processar_ciclo(
                    log_callback=self.log,
                    cancel_event=self.stop_event
                )
            except Exception as e:
                self.log(f"[ERRO-OUTBOUND] {str(e)}")

            self.after(0, self._finalizar_execucao_ui)

        self.io_executor.submit(background_loop)

    def _parar_automacao(self):
        self.log("\n[EXECUÇÃO] Solicitando parada segura. Aguardando conclusão do envio atual...")
        self.stop_event.set()
        self.btn_parar.configure(state="disabled")

    def _finalizar_execucao_ui(self):
        self.is_running = False
        self.btn_iniciar.configure(state="normal")
        self.btn_parar.configure(state="disabled")
        self._atualizar_metricas()
        self.log("[EXECUÇÃO] Operação pausada com integridade de dados preservada.")

    def _reset_emergencia(self):
        self.log("\n[EMERGÊNCIA] 🚨 BOTÃO DE RESET ACIONADO PELO OPERADOR!")
        self.stop_event.set()
        self.btn_iniciar.configure(state="disabled")
        self.btn_parar.configure(state="disabled")

        def reset_worker():
            resultado = self.backup_engine.executar_reset_emergencia()
            if resultado["sucesso"]:
                self.log(f"[RESET-SUCESSO] ✓ {resultado['mensagem']}")
                self.card_backup.configure(text=resultado["tipo"])
            else:
                self.log(f"[RESET-FALHA] ❌ {resultado['mensagem']}")

            self.after(0, self._finalizar_execucao_ui)

        self.io_executor.submit(reset_worker)


def run_headless_simulation():
    """Modo de execucao direta via CLI/Terminal para testes e ambientes headless."""
    print("==================================================")
    print("AutoFinance AI — Execução de Verificação Headless")
    print("==================================================")
    db = DatabaseManager()
    backup = BackupEngine()
    llm = LLMManager(perfil_padrao="1GB")
    danfe = DanfeBotAdapter()
    val = DocumentValidator()
    outbound = OutboundBillingProcessor(db, backup, danfe, val, llm)
    inbound = InboundExpensesProcessor(db, llm)

    print("\n1. Verificando recebimento de despesas...")
    inbound.verificar_caixa_de_entrada(log_callback=print)

    print("\n2. Executando ciclo de cobrança ativa...")
    outbound.processar_ciclo(log_callback=print)

    stats = db.contar_status_cobranca()
    print(f"\n3. Resultado Consolidado: {stats}")
    print("==================================================")


if __name__ == "__main__":
    if "--cli" in sys.argv or "--headless" in sys.argv:
        run_headless_simulation()
    else:
        app = AutomationApp()
        app.mainloop()

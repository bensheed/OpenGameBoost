"""
OpenGameBoost - Open Source Gaming Optimizer
A transparent, open-source alternative for Windows gaming optimization.
"""
import sys
import os
import math
import logging
import threading
from typing import Optional

# Ensure log directory exists
if os.name == 'nt':
    _log_dir = os.path.join(os.environ.get('APPDATA', '.'), 'OpenGameBoost')
    os.makedirs(_log_dir, exist_ok=True)
    _log_file = os.path.join(_log_dir, 'app.log')
else:
    _log_file = None

# Set up logging
_handlers = [logging.StreamHandler()]
if _log_file:
    _handlers.append(logging.FileHandler(_log_file, mode='a'))

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=_handlers
)
logger = logging.getLogger(__name__)

# Import UI library
try:
    import customtkinter as ctk
    CTK_AVAILABLE = True
except ImportError:
    CTK_AVAILABLE = False
    logger.warning("customtkinter not available, using tkinter")
    import tkinter as tk
    from tkinter import ttk

# Import services
from config import Config, add_protected_process, normalize_process_name
from services.game_detector import BUILTIN_PROTECTED_PROCESSES, SUPPORTED_GAMES
from services.suspend_service import LAUNCHER_GROUPS

# Conditional imports for Windows-specific services
if os.name == 'nt':
    from services import (
        GameDetectorService,
        MemoryService,
        NetworkService,
        PowerService,
        RegistryService,
        SuspendService,
    )


class ServiceCard(ctk.CTkFrame if CTK_AVAILABLE else object):
    """A card widget representing a service with toggle and status."""
    
    def __init__(self, parent, title: str, description: str, 
                 icon: str = "⚡", on_toggle=None, on_optimize=None):
        if CTK_AVAILABLE:
            super().__init__(parent, corner_radius=10, fg_color="#1a1a2e")
        
        self.title = title
        self.on_toggle = on_toggle
        self.on_optimize = on_optimize
        self.enabled = True
        self.status = "Ready"
        
        self._setup_ui(title, description, icon)
    
    def _setup_ui(self, title: str, description: str, icon: str):
        if not CTK_AVAILABLE:
            return
        
        # Header frame
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=15, pady=(15, 5))
        
        # Icon and title
        title_frame = ctk.CTkFrame(header, fg_color="transparent")
        title_frame.pack(side="left", fill="x", expand=True)
        
        icon_label = ctk.CTkLabel(
            title_frame, text=icon, font=("Segoe UI", 24),
            text_color="#00d4ff"
        )
        icon_label.pack(side="left", padx=(0, 10))
        
        title_label = ctk.CTkLabel(
            title_frame, text=title, font=("Segoe UI", 16, "bold"),
            text_color="#ffffff"
        )
        title_label.pack(side="left")
        
        # Toggle switch
        self.toggle_var = ctk.BooleanVar(value=True)
        self.toggle = ctk.CTkSwitch(
            header, text="", variable=self.toggle_var,
            command=self._on_toggle_changed,
            progress_color="#00d4ff", button_color="#ffffff",
            button_hover_color="#e0e0e0"
        )
        self.toggle.pack(side="right")
        
        # Description
        desc_label = ctk.CTkLabel(
            self, text=description, font=("Segoe UI", 11),
            text_color="#888888", wraplength=280, justify="left"
        )
        desc_label.pack(fill="x", padx=15, pady=(0, 10))
        
        # Status and button frame
        action_frame = ctk.CTkFrame(self, fg_color="transparent")
        action_frame.pack(fill="x", padx=15, pady=(0, 15))
        
        self.status_label = ctk.CTkLabel(
            action_frame, text="● Ready", font=("Segoe UI", 11),
            text_color="#00ff88"
        )
        self.status_label.pack(side="left")
        
        self.optimize_btn = ctk.CTkButton(
            action_frame, text="Optimize", width=80, height=28,
            font=("Segoe UI", 11), fg_color="#00d4ff",
            hover_color="#00a8cc", text_color="#000000",
            command=self._on_optimize_clicked
        )
        self.optimize_btn.pack(side="right")
    
    def _on_toggle_changed(self):
        self.enabled = self.toggle_var.get()
        if self.on_toggle:
            self.on_toggle(self.enabled)
        self._update_status()
    
    def _on_optimize_clicked(self):
        if self.on_optimize and self.enabled:
            self.set_status("Optimizing...", "#ffaa00")
            # Run optimization in thread to not block UI
            threading.Thread(target=self._run_optimization, daemon=True).start()
    
    def _run_optimization(self):
        try:
            if self.on_optimize:
                result = self.on_optimize()
                if result:
                    self.set_status_threadsafe("Optimized", "#00ff88")
                else:
                    self.set_status_threadsafe("Partial", "#ffaa00")
        except Exception as e:
            logger.error(f"Optimization error: {e}")
            self.set_status_threadsafe("Error", "#ff4444")
    
    def _update_status(self):
        if self.enabled:
            self.set_status("Ready", "#00ff88")
            self.optimize_btn.configure(state="normal")
        else:
            self.set_status("Disabled", "#666666")
            self.optimize_btn.configure(state="disabled")
    
    def set_status(self, status: str, color: str = "#00ff88"):
        """Set status - call from main thread only."""
        if CTK_AVAILABLE:
            self.status = status
            self.status_label.configure(text=f"● {status}", text_color=color)
    
    def set_status_threadsafe(self, status: str, color: str = "#00ff88"):
        """Set status from any thread - marshals to main thread."""
        if CTK_AVAILABLE:
            self.after(0, lambda: self.set_status(status, color))


class OpenGameBoostApp:
    """Main application class for OpenGameBoost."""
    
    VERSION = "1.0.0"
    
    # Window size in customtkinter's unscaled units (100% DPI). The height is
    # derived from the content at startup, see _fit_window_to_content().
    WINDOW_WIDTH = 520
    MIN_WINDOW_WIDTH = 500
    # Room for the title bar and window border, which geometry() does not include.
    WINDOW_FRAME_ALLOWANCE = 40
    
    def __init__(self):
        self.config = Config()
        self.game_mode_active = False
        
        # Initialize UI label attributes (set to None, will be created if CTK is available)
        self.mem_label = None
        self.power_label = None
        self.system_label = None
        
        # Initialize UI attributes from dead-code paths (set to None to prevent AttributeError)
        self.mode_label = None
        self.mode_indicator = None
        self.boost_btn = None
        self.game_status = None
        self.memory_card = None
        self.network_card = None
        self.power_card = None
        self.registry_card = None
        self.game_card = None
        self.protection_window = None

        # Initialize services (Windows only)
        if os.name == 'nt':
            self.suspend_service = SuspendService()
            self.game_detector = GameDetectorService()
            self.memory_service = MemoryService()
            self.network_service = NetworkService()
            self.power_service = PowerService()
            self.registry_service = RegistryService()
            
            # Configure services from config
            self._configure_services()
            
            # Set up game detection callbacks
            self.game_detector.on_game_detected = self._on_game_detected
            self.game_detector.on_game_closed = self._on_game_closed
        else:
            self.suspend_service = None
            self.game_detector = None
            self.memory_service = None
            self.network_service = None
            self.power_service = None
            self.registry_service = None
        
        # Set up UI
        self._setup_ui()
    
    def _configure_services(self):
        """Configure services from saved config."""
        if self.game_detector:
            self.game_detector.enabled = self.config.get("game_detector", "enabled", False)
            self.game_detector.auto_optimize = self.config.get("game_detector", "auto_optimize", True)
        
        if self.memory_service:
            self.memory_service.enabled = self.config.get("memory", "enabled", True)
        
        if self.network_service:
            self.network_service.enabled = self.config.get("network", "enabled", True)
            self.network_service.disable_nagle = self.config.get("network", "disable_nagle", True)
            self.network_service.disable_netbios = self.config.get("network", "disable_netbios", True)
        
        if self.power_service:
            self.power_service.enabled = self.config.get("power", "enabled", True)
        
        if self.registry_service:
            self.registry_service.enabled = self.config.get("registry", "enabled", True)

        self._apply_protection()

    def _user_protected_apps(self) -> list:
        """Programs the user added to the protected list."""
        apps = self.config.get("protection", "processes", [])
        return [name for name in apps if isinstance(name, str)] if isinstance(apps, list) else []

    def _kept_launchers(self) -> list:
        """Launchers the user keeps running even when Suspend Launchers is on."""
        kept = self.config.get("game_mode", "launchers_kept_running", [])
        return [name for name in kept if isinstance(name, str)] if isinstance(kept, list) else []
    
    def _apply_protection(self):
        """Tell the services which programs and launchers to leave alone."""
        protected = set(BUILTIN_PROTECTED_PROCESSES)
        protected.update(name.lower() for name in self._user_protected_apps())

        if self.suspend_service:
            self.suspend_service.set_protected_processes(protected)
            self.suspend_service.set_kept_launchers(self._kept_launchers())

        if self.memory_service:
            self.memory_service.set_excluded_processes(sorted(protected))

    def _save_setting(self, section: str, key: str, value):
        """Save one setting to config.json straight away."""
        self.config.set(section, key, value)
        self.config.save()

    def _setting_var(self, key: str, default: bool):
        """A Game Mode toggle that starts from, and saves to, config.json."""
        var = ctk.BooleanVar(value=bool(self.config.get("game_mode", key, default)))
        var.trace_add("write", lambda *_: self._save_setting("game_mode", key, var.get()))
        return var

    def _setup_ui(self):
        """Set up the main UI window."""
        if CTK_AVAILABLE:
            ctk.set_appearance_mode("dark")
            ctk.set_default_color_theme("blue")
            
            self.root = ctk.CTk()
            self.root.title("OpenGameBoost")
            self.root.configure(fg_color="#0a0a12")
            
            # Set window icon (if available)
            try:
                self.root.iconbitmap("assets/icon.ico")
            except:
                pass
            
            # Configure grid
            self.root.grid_columnconfigure(0, weight=1)
            self.root.grid_rowconfigure(1, weight=1)
            
            # Create the focused UI, then size the window to fit it
            self._create_main_ui()
            self._fit_window_to_content()
        else:
            # Fallback to basic tkinter
            self.root = tk.Tk()
            self.root.title("OpenGameBoost")
            self.root.geometry("420x650")
            label = tk.Label(self.root, text="OpenGameBoost - Install customtkinter for full UI")
            label.pack(pady=20)
    
    def _fit_window_to_content(self):
        """Size the window to the height its content needs, capped to the usable
        screen height, and center it on the screen.
        
        Units: customtkinter scales the width/height given to geometry() by the
        window scaling factor (the Windows display scale, e.g. 1.5 at 150%), while
        winfo_reqheight() and the work area are in physical pixels. Physical values
        are divided by the scaling before they are passed to geometry().
        """
        root = self.root
        root.update_idletasks()
        scaling = ctk.ScalingTracker.get_window_scaling(root)
        
        needed = math.ceil(root.winfo_reqheight() / scaling)
        left, top, right, bottom = self._get_work_area()
        frame = round(self.WINDOW_FRAME_ALLOWANCE * scaling)
        available = int((bottom - top - frame) / scaling)
        height = max(1, min(needed, available))
        width = self.WINDOW_WIDTH
        
        root.minsize(self.MIN_WINDOW_WIDTH, height)
        
        # The +x+y offsets are not scaled by customtkinter: they are physical pixels.
        x = left + max(0, (right - left - round(width * scaling)) // 2)
        y = top + max(0, (bottom - top - round(height * scaling) - frame) // 2)
        root.geometry(f"{width}x{height}+{x}+{y}")
        
        if needed > available:
            logger.warning(
                f"Screen too short for the full window: need {needed}px, "
                f"have {available}px (scaling {scaling:g})"
            )
    
    def _get_work_area(self):
        """Return (left, top, right, bottom) of the usable screen area in physical
        pixels: the monitor's work area (excluding the taskbar) on Windows, the
        whole screen elsewhere."""
        if sys.platform.startswith("win"):
            try:
                import ctypes
                from ctypes import wintypes
                
                class MONITORINFO(ctypes.Structure):
                    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
                
                # A private WinDLL instance, so setting argtypes/restype here does not
                # change the shared ctypes.windll.user32 that customtkinter also uses.
                user32 = ctypes.WinDLL("user32")
                user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
                user32.MonitorFromWindow.restype = wintypes.HMONITOR
                user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
                user32.GetMonitorInfoW.restype = wintypes.BOOL
                
                # Same monitor lookup customtkinter uses for its DPI scaling
                monitor = user32.MonitorFromWindow(self.root.winfo_id(), 2)  # MONITOR_DEFAULTTONEAREST
                info = MONITORINFO()
                info.cbSize = ctypes.sizeof(MONITORINFO)
                if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                    work = info.rcWork
                    return work.left, work.top, work.right, work.bottom
            except Exception as e:
                logger.warning(f"Could not read the monitor work area: {e}")
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()
    
    def _create_main_ui(self):
        """Create the main focused UI - Game Mode with toggles."""
        # Vertical spacing is kept tight so the whole window fits on short screens
        # (768 px laptops, or 1080p at 150% scaling). Labels get an explicit height
        # close to their text height: CTkLabel defaults to 28 px, which is taller than
        # most of the small text here. A label never shrinks below its text, so these
        # heights cannot clip text.

        # Main container
        main_frame = ctk.CTkFrame(self.root, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=20, pady=(14, 12))
        
        # === LOGO SECTION ===
        logo_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
        logo_frame.pack()
        
        # Logo icon
        logo = ctk.CTkLabel(
            logo_frame, text="⚡", font=("Segoe UI", 36),
            text_color="#00d4ff", height=40
        )
        logo.pack()
        
        title = ctk.CTkLabel(
            logo_frame, text="OpenGameBoost",
            font=("Segoe UI", 18, "bold"), text_color="#ffffff",
            height=24
        )
        title.pack()
        
        subtitle = ctk.CTkLabel(
            logo_frame, text="Open Source Gaming Optimizer",
            font=("Segoe UI", 10), text_color="#666666", height=16
        )
        subtitle.pack()
        
        # === MAIN GAME MODE BUTTON ===
        self.game_mode_btn = ctk.CTkButton(
            main_frame,
            text="ACTIVATE GAME MODE",
            width=260, height=45,
            font=("Segoe UI", 14, "bold"),
            fg_color="#00d4ff",
            hover_color="#00a8cc",
            text_color="#000000",
            corner_radius=10,
            command=self._toggle_game_mode
        )
        self.game_mode_btn.pack(pady=(14, 8))
        
        # Status indicator
        self.status_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
        self.status_frame.pack(pady=(0, 14))
        
        self.status_indicator = ctk.CTkLabel(
            self.status_frame, text="●", font=("Segoe UI", 14),
            text_color="#666666", height=20
        )
        self.status_indicator.pack(side="left", padx=(0, 8))
        
        self.status_text = ctk.CTkLabel(
            self.status_frame, text="Ready",
            font=("Segoe UI", 12), text_color="#888888", height=20
        )
        self.status_text.pack(side="left")
        
        # === TWO COLUMN LAYOUT FOR TOGGLES ===
        columns_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
        columns_frame.pack(fill="x")
        columns_frame.grid_columnconfigure((0, 1), weight=1)
        
        # --- LEFT COLUMN: GAME MODE MODULES ---
        left_frame = ctk.CTkFrame(columns_frame, fg_color="#12121e", corner_radius=12)
        left_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        
        left_header = ctk.CTkFrame(left_frame, fg_color="transparent")
        left_header.pack(fill="x", padx=15, pady=(10, 6))

        # Same height as the link button, and as the ADVANCED title, so the
        # toggle rows of both columns line up
        left_title = ctk.CTkLabel(
            left_header, text="GAME MODE",
            font=("Segoe UI", 9, "bold"), text_color="#666666", height=20
        )
        left_title.pack(side="left")

        # Opens the protected apps and launcher choices
        protect_link = ctk.CTkButton(
            left_header, text="Protected apps ›",
            width=10, height=20,
            font=("Segoe UI", 9, "bold"),
            fg_color="transparent", hover_color="#1a1a2e",
            text_color="#00d4ff",
            command=self._open_protection_window
        )
        protect_link.pack(side="right")
        
        # Toggle: Suspend Explorer
        self.suspend_explorer_var = self._setting_var("suspend_explorer", True)
        self._create_toggle_row_compact(
            left_frame, "Suspend Explorer",
            self.suspend_explorer_var,
            desc="Pause desktop shell"
        )
        
        # Toggle: Suspend Browsers
        self.suspend_browsers_var = self._setting_var("suspend_browsers", True)
        self._create_toggle_row_compact(
            left_frame, "Suspend Browsers",
            self.suspend_browsers_var,
            desc="Pause Chrome, Firefox, Edge"
        )
        
        # Toggle: Suspend Launchers
        self.suspend_launchers_var = self._setting_var("suspend_launchers", False)
        self._create_toggle_row_compact(
            left_frame, "Suspend Launchers",
            self.suspend_launchers_var,
            desc="Off by default: can stop games launching"
        )
        
        # Toggle: Memory Optimization
        self.memory_opt_var = self._setting_var("memory_optimization", True)
        self._create_toggle_row_compact(
            left_frame, "Memory Optimization",
            self.memory_opt_var,
            last=True,
            desc="Flush unused RAM"
        )
        
        # --- RIGHT COLUMN: ADVANCED ---
        right_frame = ctk.CTkFrame(columns_frame, fg_color="#12121e", corner_radius=12)
        right_frame.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        
        right_title = ctk.CTkLabel(
            right_frame, text="ADVANCED",
            font=("Segoe UI", 9, "bold"), text_color="#666666", height=20
        )
        right_title.pack(anchor="w", padx=15, pady=(10, 6))
        
        # Toggle: Power Optimization
        self.power_opt_var = self._setting_var("high_performance_power", True)
        self._create_toggle_row_compact(
            right_frame, "High Perf. Power",
            self.power_opt_var,
            desc="Use performance power plan"
        )
        
        # Toggle: Network Optimization
        self.network_opt_var = self._setting_var("network_tweaks", False)
        self._create_toggle_row_compact(
            right_frame, "Network Tweaks",
            self.network_opt_var,
            desc="Disable Nagle, NetBIOS"
        )
        
        # Toggle: GPU & Registry Tweaks
        self.registry_opt_var = self._setting_var("gpu_priority", False)
        self._create_toggle_row_compact(
            right_frame, "GPU Priority",
            self.registry_opt_var,
            desc="Set GPU scheduling priority"
        )
        
        # Toggle: Auto Game Detection
        self.game_detect_var = ctk.BooleanVar(
            value=bool(self.config.get("game_detector", "enabled", False))
        )
        self._create_toggle_row_compact(
            right_frame, "Auto Detection",
            self.game_detect_var,
            last=True,
            command=self._toggle_game_detection,
            desc="Activate when games launch"
        )
        
        # === SYSTEM INFO SECTION ===
        info_frame = ctk.CTkFrame(main_frame, fg_color="#12121e", corner_radius=10)
        info_frame.pack(fill="x", pady=(10, 0))
        info_frame.grid_columnconfigure((0, 1, 2), weight=1)
        
        # Memory info
        self.mem_label = ctk.CTkLabel(
            info_frame, text="Memory: --", font=("Segoe UI", 10),
            text_color="#888888", height=20
        )
        self.mem_label.grid(row=0, column=0, padx=10, pady=6)
        
        # Power info
        self.power_label = ctk.CTkLabel(
            info_frame, text="Power: --", font=("Segoe UI", 10),
            text_color="#888888", height=20
        )
        self.power_label.grid(row=0, column=1, padx=10, pady=6)
        
        # System type
        self.system_label = ctk.CTkLabel(
            info_frame, text="System: --", font=("Segoe UI", 10),
            text_color="#888888", height=20
        )
        self.system_label.grid(row=0, column=2, padx=10, pady=6)
        
        # Update system info
        self._update_system_info()
        
        # === FOOTER ===
        footer = ctk.CTkFrame(main_frame, fg_color="transparent")
        footer.pack(side="bottom", fill="x", pady=(12, 0))
        
        # Copy specs button
        specs_btn = ctk.CTkButton(
            footer,
            text="📋 Copy System Specs",
            width=200, height=32,
            font=("Segoe UI", 11),
            fg_color="transparent",
            hover_color="#1a1a2e",
            text_color="#00d4ff",
            border_width=1,
            border_color="#333344",
            command=self._copy_specs
        )
        specs_btn.pack(pady=(0, 6))
        
        version_label = ctk.CTkLabel(
            footer, text=f"v{self.VERSION} • Open Source • MIT License",
            font=("Segoe UI", 9), text_color="#444444", height=16
        )
        version_label.pack()
    
    def _create_toggle_row_compact(self, parent, title: str,
                                    variable: ctk.BooleanVar, last: bool = False,
                                    command: callable = None, desc: str = None):
        """Create a compact toggle row with title and optional description."""
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=15, pady=(0, 12 if last else 8))
        
        text_frame = ctk.CTkFrame(row, fg_color="transparent")
        text_frame.pack(side="left", fill="x", expand=True)
        
        title_label = ctk.CTkLabel(
            text_frame, text=title,
            font=("Segoe UI", 11), text_color="#ffffff",
            anchor="w", height=18
        )
        title_label.pack(anchor="w")
        
        if desc:
            desc_label = ctk.CTkLabel(
                text_frame, text=desc,
                font=("Segoe UI", 8), text_color="#555555",
                anchor="w", height=14
            )
            desc_label.pack(anchor="w")
        
        toggle = ctk.CTkSwitch(
            row, text="", variable=variable,
            width=40, height=20,
            progress_color="#00d4ff",
            button_color="#ffffff",
            button_hover_color="#e0e0e0",
            fg_color="#333344",
            command=command
        )
        toggle.pack(side="right")
    
    # === PROTECTED APPS WINDOW ===

    def _open_protection_window(self):
        """Open the window for protected apps and launcher choices."""
        if self.protection_window is not None and self.protection_window.winfo_exists():
            self.protection_window.focus()
            return

        win = ctk.CTkToplevel(self.root)
        win.title("Protected Apps")
        win.geometry("460x580")
        win.minsize(420, 520)
        win.configure(fg_color="#0a0a12")
        win.transient(self.root)
        self.protection_window = win

        tabs = ctk.CTkTabview(
            win, fg_color="#12121e",
            segmented_button_selected_color="#0090b0",
            segmented_button_selected_hover_color="#00a8cc",
        )
        tabs.pack(fill="both", expand=True, padx=15, pady=(5, 15))
        self._build_apps_tab(tabs.add("Apps"))
        self._build_launchers_tab(tabs.add("Launchers"))

        # CTkToplevel can open behind the main window on Windows
        win.after(150, lambda: (win.lift(), win.focus()))

    def _section_label(self, parent, text: str):
        """A small grey heading, matching the main window's section titles."""
        label = ctk.CTkLabel(
            parent, text=text,
            font=("Segoe UI", 9, "bold"), text_color="#666666"
        )
        label.pack(anchor="w", padx=10, pady=(12, 4))

    def _build_apps_tab(self, parent):
        """Protected apps: never paused, never memory-trimmed."""
        intro = ctk.CTkLabel(
            parent,
            text=("Game Mode never pauses these programs or trims their memory. "
                  "Add games that aren't detected automatically, and apps you use "
                  "while playing, like Discord or OBS."),
            font=("Segoe UI", 11), text_color="#aaaaaa",
            wraplength=380, justify="left", anchor="w"
        )
        intro.pack(anchor="w", fill="x", padx=10, pady=(5, 10))

        add_row = ctk.CTkFrame(parent, fg_color="transparent")
        add_row.pack(fill="x", padx=10)

        self.protect_entry = ctk.CTkComboBox(
            add_row, values=self._running_process_names(),
            font=("Segoe UI", 11), border_color="#333344",
            button_color="#333344", button_hover_color="#444455"
        )
        self.protect_entry.set("")
        self.protect_entry.pack(side="left", fill="x", expand=True)
        self.protect_entry.bind("<Return>", lambda _event: self._add_protected_app())

        add_btn = ctk.CTkButton(
            add_row, text="Add", width=70,
            font=("Segoe UI", 11, "bold"),
            fg_color="#00d4ff", hover_color="#00a8cc", text_color="#000000",
            command=self._add_protected_app
        )
        add_btn.pack(side="left", padx=(8, 0))

        self.protect_message = ctk.CTkLabel(
            parent, text="Pick a running app, or type its .exe name.",
            font=("Segoe UI", 9), text_color="#666666", anchor="w"
        )
        self.protect_message.pack(anchor="w", padx=10, pady=(2, 0))

        self._section_label(parent, "YOUR APPS")
        self.protected_list_frame = ctk.CTkScrollableFrame(
            parent, fg_color="#0a0a12", height=140
        )
        self.protected_list_frame.pack(fill="x", padx=10)
        self._refresh_protected_list()

        self._section_label(parent, "ALWAYS PROTECTED")
        games = ctk.CTkLabel(
            parent,
            text="Supported games: " + ", ".join(sorted(SUPPORTED_GAMES, key=str.lower)) + ".",
            font=("Segoe UI", 10), text_color="#888888",
            wraplength=380, justify="left", anchor="w"
        )
        games.pack(anchor="w", fill="x", padx=10)

    def _build_launchers_tab(self, parent):
        """Which launchers Suspend Launchers pauses."""
        intro = ctk.CTkLabel(
            parent,
            text=("Suspend Launchers is off by default, because a paused launcher "
                  "can't start games. When it's on, Game Mode pauses the launchers "
                  "ticked here. Untick any launcher your games need."),
            font=("Segoe UI", 11), text_color="#aaaaaa",
            wraplength=380, justify="left", anchor="w"
        )
        intro.pack(anchor="w", fill="x", padx=10, pady=(5, 10))

        kept = set(self._kept_launchers())
        for launcher in LAUNCHER_GROUPS:
            var = ctk.BooleanVar(value=launcher not in kept)
            checkbox = ctk.CTkCheckBox(
                parent, text=launcher, variable=var,
                font=("Segoe UI", 11), text_color="#ffffff",
                fg_color="#00d4ff", hover_color="#00a8cc",
                checkmark_color="#000000", border_color="#555566",
                command=lambda name=launcher, v=var: self._set_launcher_paused(name, v.get())
            )
            checkbox.pack(anchor="w", padx=15, pady=4)

    def _running_process_names(self) -> list:
        """Names of running programs, for the add box's drop-down."""
        try:
            import psutil
            names = {
                proc.info["name"] for proc in psutil.process_iter(["name"])
                if proc.info.get("name")
            }
        except Exception:
            return []
        return sorted(
            (name for name in names
             if name.lower().endswith(".exe")
             and name.lower() not in BUILTIN_PROTECTED_PROCESSES),
            key=str.lower
        )

    def _refresh_protected_list(self):
        """Redraw the user's protected apps."""
        frame = self.protected_list_frame
        for child in frame.winfo_children():
            child.destroy()

        apps = self._user_protected_apps()
        if not apps:
            empty = ctk.CTkLabel(
                frame, text="Nothing added yet.",
                font=("Segoe UI", 11), text_color="#555555"
            )
            empty.pack(anchor="w", padx=5, pady=5)
            return

        for name in apps:
            row = ctk.CTkFrame(frame, fg_color="transparent")
            row.pack(fill="x", pady=2)
            label = ctk.CTkLabel(
                row, text=name, font=("Segoe UI", 11),
                text_color="#ffffff", anchor="w"
            )
            label.pack(side="left", padx=5)
            remove_btn = ctk.CTkButton(
                row, text="Remove", width=70, height=24,
                font=("Segoe UI", 10),
                fg_color="transparent", hover_color="#1a1a2e",
                text_color="#ff6666", border_width=1, border_color="#333344",
                command=lambda n=name: self._remove_protected_app(n)
            )
            remove_btn.pack(side="right", padx=5)

    def _set_protect_message(self, text: str, error: bool = False):
        """Show a short note under the add box."""
        self.protect_message.configure(
            text=text, text_color="#ff6666" if error else "#00d4ff"
        )

    def _add_protected_app(self):
        """Add the program in the add box to the protected list."""
        name = normalize_process_name(self.protect_entry.get())
        if not name:
            self._set_protect_message("Pick or type a program first.", error=True)
            return
        if name.lower() in BUILTIN_PROTECTED_PROCESSES:
            self._set_protect_message(f"{name} is a supported game, so it's already protected.")
            return

        apps = self._user_protected_apps()
        if not add_protected_process(apps, name):
            self._set_protect_message(f"{name} is already on the list.")
            return

        self._save_protected_apps(apps)
        self.protect_entry.set("")
        self._set_protect_message(f"Added {name}. Game Mode will leave it alone.")

    def _remove_protected_app(self, name: str):
        """Take a program off the protected list."""
        apps = [app for app in self._user_protected_apps() if app.lower() != name.lower()]
        self._save_protected_apps(apps)
        self._set_protect_message(f"Removed {name}.")

    def _save_protected_apps(self, apps: list):
        """Save the protected list and apply it to the services."""
        self._save_setting("protection", "processes", apps)
        self._apply_protection()
        self._refresh_protected_list()

    def _set_launcher_paused(self, launcher: str, paused: bool):
        """Choose whether Suspend Launchers pauses this launcher."""
        kept = [name for name in self._kept_launchers() if name != launcher]
        if not paused:
            kept.append(launcher)
        self._save_setting("game_mode", "launchers_kept_running", kept)
        self._apply_protection()

    def _toggle_game_detection(self):
        """Toggle auto game detection on/off."""
        enabled = self.game_detect_var.get()
        self._save_setting("game_detector", "enabled", enabled)
        if self.game_detector:
            self.game_detector.enabled = enabled

        if enabled:
            # Enable game detection
            if self.game_detector:
                self.game_detector.on_game_detected = self._on_game_detected
                self.game_detector.on_game_closed = self._on_game_closed
                self.game_detector.start()
                logger.info("Game detection enabled")
        else:
            # Disable game detection
            if self.game_detector:
                self.game_detector.stop()
                logger.info("Game detection disabled")
    
    def _toggle_game_mode(self):
        """Toggle Game Mode on/off."""
        if self.game_mode_active:
            self._deactivate_game_mode()
        else:
            self._activate_game_mode()
    
    def _activate_game_mode(self):
        """Activate Game Mode - suspend processes and apply optimizations."""
        self.game_mode_btn.configure(
            text="⏳ Activating...",
            state="disabled"
        )
        self.root.update()
        
        def run_activation():
            try:
                results = {"suspended": 0}
                
                # Configure and run suspend service from toggles
                if self.suspend_service:
                    self.suspend_service.should_suspend_explorer = self.suspend_explorer_var.get()
                    self.suspend_service.should_suspend_browsers = self.suspend_browsers_var.get()
                    self.suspend_service.should_suspend_launchers = self.suspend_launchers_var.get()
                    
                    result = self.suspend_service.activate_game_mode()
                    results["suspended"] = result.get("total_suspended", 0)
                
                # Memory optimization
                if self.memory_opt_var.get() and self.memory_service:
                    self.memory_service.optimize_memory()
                
                # Power optimization
                if self.power_opt_var.get() and self.power_service:
                    self.power_service.set_high_performance()
                
                # Network optimization
                if self.network_opt_var.get() and self.network_service:
                    self.network_service.optimize_network()
                
                # GPU/Registry tweaks
                if self.registry_opt_var.get() and self.registry_service:
                    self.registry_service.apply_all_optimizations()
                
                # Update UI on main thread
                self.root.after(0, lambda: self._on_game_mode_activated(results))
                
            except Exception as e:
                logger.error(f"Activation error: {e}")
                self.root.after(0, self._on_game_mode_error)
        
        threading.Thread(target=run_activation, daemon=True).start()
    
    def _on_game_mode_activated(self, results):
        """Called when Game Mode is activated."""
        self.game_mode_active = True
        self.game_mode_btn.configure(
            text="DEACTIVATE GAME MODE",
            fg_color="#ff4444",
            hover_color="#cc3333",
            text_color="#ffffff",
            state="normal"
        )
        self.status_indicator.configure(text_color="#00ff88")
        self.status_text.configure(
            text=f"Active • {results.get('suspended', 0)} processes suspended",
            text_color="#00ff88"
        )
    
    def _deactivate_game_mode(self):
        """Deactivate Game Mode - resume all suspended processes."""
        self.game_mode_btn.configure(
            text="⏳ Restoring...",
            state="disabled"
        )
        self.root.update()
        
        def run_deactivation():
            try:
                # Resume suspended processes
                if self.suspend_service:
                    self.suspend_service.deactivate_game_mode()
                
                # Restore power plan
                if self.power_service:
                    self.power_service.restore_power_plan()
                
                # Restore network settings (if they were changed)
                if self.network_opt_var.get() and self.network_service:
                    self.network_service.restore_network()
                
                self.root.after(0, self._on_game_mode_deactivated)
                
            except Exception as e:
                logger.error(f"Deactivation error: {e}")
                self.root.after(0, self._on_game_mode_error)
        
        threading.Thread(target=run_deactivation, daemon=True).start()
    
    def _on_game_mode_deactivated(self):
        """Called when Game Mode is deactivated."""
        self.game_mode_active = False
        self.game_mode_btn.configure(
            text="ACTIVATE GAME MODE",
            fg_color="#00d4ff",
            hover_color="#00a8cc",
            text_color="#000000",
            state="normal"
        )
        self.status_indicator.configure(text_color="#666666")
        self.status_text.configure(text="Ready", text_color="#888888")
    
    def _on_game_mode_error(self):
        """Called when an error occurs."""
        self.game_mode_active = False
        self.game_mode_btn.configure(
            text="ACTIVATE GAME MODE",
            fg_color="#00d4ff",
            hover_color="#00a8cc",
            text_color="#000000",
            state="normal"
        )
        self.status_indicator.configure(text_color="#ff4444")
        self.status_text.configure(text="Error - check logs", text_color="#ff4444")
    
    def _copy_specs(self):
        """Copy system specs to clipboard."""
        specs = []
        specs.append("=== OpenGameBoost System Specs ===")
        
        if self.memory_service:
            mem = self.memory_service.get_memory_info()
            specs.append(f"RAM: {mem.get('total_gb', 'N/A')} GB")
        
        if self.power_service:
            specs.append(f"Power Plan: {self.power_service.get_current_plan_name()}")
            system_type = "Desktop" if self.power_service.is_desktop else "Laptop"
            specs.append(f"System Type: {system_type}")
        
        try:
            import platform
            specs.append(f"OS: {platform.system()} {platform.release()}")
            specs.append(f"Processor: {platform.processor()}")
        except:
            pass
        
        specs_text = "\n".join(specs)
        
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(specs_text)
            self.status_text.configure(text="Specs copied!", text_color="#00d4ff")
            self.root.after(2000, lambda: self.status_text.configure(
                text="Ready" if not self.game_mode_active else f"Active",
                text_color="#888888" if not self.game_mode_active else "#00ff88"
            ))
        except Exception as e:
            logger.error(f"Failed to copy specs: {e}")

    def _toggle_service(self, service: str, enabled: bool):
        """Toggle a service on/off."""
        self.config.set(service, "enabled", enabled)
        self.config.save()
        
        if service == "memory" and self.memory_service:
            self.memory_service.enabled = enabled
        elif service == "network" and self.network_service:
            self.network_service.enabled = enabled
        elif service == "power" and self.power_service:
            self.power_service.enabled = enabled
        elif service == "registry" and self.registry_service:
            self.registry_service.enabled = enabled
        elif service == "game_detector" and self.game_detector:
            self.game_detector.enabled = enabled
            if enabled:
                self.game_detector.start()
            else:
                self.game_detector.stop()
    
    def _optimize_memory(self) -> bool:
        """Run memory optimization."""
        if not self.memory_service:
            return False
        result = self.memory_service.optimize_memory()
        logger.info(f"Memory optimization: {result}")
        self.root.after(0, self._update_system_info)
        return result.get("status") == "completed"
    
    def _optimize_network(self) -> bool:
        """Run network optimization."""
        if not self.network_service:
            return False
        result = self.network_service.optimize_network()
        logger.info(f"Network optimization: {result}")
        return result.get("status") == "completed"
    
    def _optimize_power(self) -> bool:
        """Run power optimization."""
        if not self.power_service:
            return False
        result = self.power_service.optimize_power_settings()
        logger.info(f"Power optimization: {result}")
        self.root.after(0, self._update_system_info)
        return result.get("status") == "completed"
    
    def _optimize_registry(self) -> bool:
        """Run registry optimization."""
        if not self.registry_service:
            return False
        result = self.registry_service.apply_all_optimizations()
        logger.info(f"Registry optimization: {result}")
        return result.get("status") == "completed"
    
    def _scan_games(self) -> bool:
        """Scan for running games."""
        if not self.game_detector:
            return False
        self.game_detector._check_games()
        games = self.game_detector.get_running_games()
        if games:
            if self.game_status:
                self.game_status.configure(text=f"Detected: {', '.join(games)}")
            self._set_game_mode(True)
        else:
            if self.game_status:
                self.game_status.configure(text="No games detected")
            self._set_game_mode(False)
        return True
    
    def _boost_all(self):
        """Apply all optimizations."""
        if self.boost_btn:
            self.boost_btn.configure(text="⏳ Boosting...", state="disabled")
        
        def update_card_status(card, status, color):
            """Helper to update card status on main thread."""
            if card:
                self.root.after(0, lambda: card.set_status(status, color))
        
        def run_boost():
            try:
                results = []
                if self.memory_service and self.memory_service.enabled:
                    update_card_status(self.memory_card, "Optimizing...", "#ffaa00")
                    results.append(self._optimize_memory())
                    update_card_status(self.memory_card, "Optimized", "#00ff88")
                
                if self.network_service and self.network_service.enabled:
                    update_card_status(self.network_card, "Optimizing...", "#ffaa00")
                    results.append(self._optimize_network())
                    update_card_status(self.network_card, "Optimized", "#00ff88")
                
                if self.power_service and self.power_service.enabled:
                    update_card_status(self.power_card, "Optimizing...", "#ffaa00")
                    results.append(self._optimize_power())
                    update_card_status(self.power_card, "Optimized", "#00ff88")
                
                if self.registry_service and self.registry_service.enabled:
                    update_card_status(self.registry_card, "Optimizing...", "#ffaa00")
                    results.append(self._optimize_registry())
                    update_card_status(self.registry_card, "Optimized", "#00ff88")
                
                # Marshal _set_game_mode to main thread
                self.root.after(0, lambda: self._set_game_mode(True))
                logger.info("All optimizations applied")
            finally:
                if self.boost_btn:
                    self.root.after(0, lambda: self.boost_btn.configure(
                        text="🚀 BOOST NOW", state="normal"
                    ))
        
        threading.Thread(target=run_boost, daemon=True).start()
    
    def _restore_all(self):
        """Restore all settings to defaults."""
        if self.power_service:
            self.power_service.restore_power_plan()
        if self.network_service:
            self.network_service.restore_network()
        
        self._set_game_mode(False)
        self._update_system_info()
        
        # Reset card statuses
        for card in [self.memory_card, self.network_card, 
                     self.power_card, self.registry_card, self.game_card]:
            if card:
                card.set_status("Ready", "#00ff88")
        
        logger.info("All settings restored to defaults")
    
    def _set_game_mode(self, active: bool):
        """Set the game mode indicator."""
        self.game_mode_active = active
        if active:
            if self.mode_label:
                self.mode_label.configure(text="GAME MODE ACTIVE", text_color="#00ff88")
            if self.mode_indicator:
                self.mode_indicator.configure(text_color="#00ff88")
        else:
            if self.mode_label:
                self.mode_label.configure(text="STANDBY MODE", text_color="#666666")
            if self.mode_indicator:
                self.mode_indicator.configure(text_color="#666666")
    
    def _update_system_info(self):
        """Update the system information display."""
        try:
            # Memory info
            if self.memory_service and self.mem_label:
                mem_info = self.memory_service.get_memory_info()
                if "percent" in mem_info:
                    self.mem_label.configure(
                        text=f"Memory: {mem_info['used_gb']:.1f} / {mem_info['total_gb']:.1f} GB ({mem_info['percent']:.0f}%)"
                    )
            
            # Power info
            if self.power_service and self.power_label:
                plan = self.power_service.get_current_plan_name()
                self.power_label.configure(text=f"Power: {plan}")
                
                if self.system_label:
                    system_type = "Desktop" if self.power_service.is_desktop else "Laptop"
                    self.system_label.configure(text=f"System: {system_type}")
        except Exception as e:
            logger.error(f"Error updating system info: {e}")
    
    def _on_game_detected(self, game_name: str):
        """Handle game detection event."""
        logger.info(f"Game detected: {game_name}")
        self.root.after(0, lambda: self._handle_game_detected(game_name))
    
    def _handle_game_detected(self, game_name: str):
        """Handle game detection on main thread."""
        if self.game_status:
            self.game_status.configure(text=f"🎮 Playing: {game_name}")
        if self.game_detector and self.game_detector.auto_optimize:
            self._boost_all()
    
    def _on_game_closed(self, game_name: str):
        """Handle game closed event."""
        logger.info(f"Game closed: {game_name}")
        self.root.after(0, lambda: self._handle_game_closed(game_name))
    
    def _handle_game_closed(self, game_name: str):
        """Handle game closed on main thread."""
        games = self.game_detector.get_running_games() if self.game_detector else []
        if games:
            if self.game_status:
                self.game_status.configure(text=f"Detected: {', '.join(games)}")
        else:
            if self.game_status:
                self.game_status.configure(text="No games detected")
            self._restore_all()
    
    def _open_github(self):
        """Open the GitHub repository."""
        import webbrowser
        webbrowser.open("https://github.com/opengameboost/opengameboost")
    
    def run(self):
        """Run the application."""
        # Start game detector if enabled (default False to match UI toggle)
        if self.game_detector and self.config.get("game_detector", "enabled", False):
            self.game_detector.start()
        
        # Update system info periodically
        def update_loop():
            self._update_system_info()
            self.root.after(5000, update_loop)
        
        self.root.after(1000, update_loop)
        
        # Handle window close
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        
        # Run the main loop
        self.root.mainloop()
    
    def _on_close(self):
        """Handle application close."""
        # Resume any suspended processes before closing
        if self.suspend_service:
            try:
                self.suspend_service.deactivate_game_mode()
                logger.info("Resumed suspended processes on app close")
            except Exception as e:
                logger.error(f"Failed to resume suspended processes: {e}")
        
        if self.game_mode_active:
            if self.power_service:
                try:
                    self.power_service.restore_power_plan()
                except Exception as e:
                    logger.error(f"Failed to restore power plan: {e}")
            if self.network_service:
                try:
                    self.network_service.restore_network()
                except Exception as e:
                    logger.error(f"Failed to restore network settings: {e}")
        
        if self.game_detector:
            self.game_detector.stop()
        self.config.save()
        self.root.destroy()


def main():
    """Main entry point."""
    # Ensure app data directory exists
    appdata = os.environ.get('APPDATA', os.path.expanduser('~'))
    app_dir = os.path.join(appdata, 'OpenGameBoost')
    os.makedirs(app_dir, exist_ok=True)
    
    # Check for admin rights on Windows
    if os.name == 'nt':
        try:
            import ctypes
            is_admin = ctypes.windll.shell32.IsUserAnAdmin()
            if not is_admin:
                logger.warning("Running without admin rights - some features may be limited")
        except:
            pass
    
    # Create and run app
    app = OpenGameBoostApp()
    app.run()


if __name__ == "__main__":
    main()

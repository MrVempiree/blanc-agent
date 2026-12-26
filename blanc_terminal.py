"""Blanc terminal interface. Fully terminal-based: no web UI, no logo,
no character. Clean professional English terminal, stdlib only.

Patterns taken from the best terminal agents (Claude Code / Aider /
Gemini CLI / OpenHands CLI): streaming replies, slash commands, tool
approval in-terminal, diff preview before file writes, session
save/resume, command history, context/token display, Ctrl+C safe stop,
headless one-shot prompt, doctor, first-run setup wizard.
"""
import getpass
import json
import os
import sys
import time
from pathlib import Path

import blanc
from blanc import (BASE_DIR, DEFAULT_DB, DEFAULT_WORKSPACE, MODES, ApprovalGate,
                   BlancAgent,
                   MemoryStore, MockProvider, ProviderChain, Tools,
                   build_providers, load_env, make_gate)

HELP = """Commands:
  /help                 Show this help
  /setup                Setup wizard (provider, key to .env, fetch + pick model)
  /model                Show current provider/model
  /model <name>         Switch model for this session
  /models               Fetch model list from provider and pick one
  /mode <name>          normal | dev | cyber | research | writing | trade
  /agents               List the 10 specialist sub-agents
  /parallel t1 | t2     Run tasks with parallel sub-agents
  /memory [word]        Search memory        /forget <id>   /correct <id> <text>
  /goals                List goals           /reminders     List reminders
  /tools                List tools           /connectors    Connector status
  /bugbounty            Bug bounty: gate, brake, mail cap, held reports
  /trade                Paper trading report (paper only, never real money)
  /voice                Voice status (terminal build: text first)
  /permission on|off    Full Permission Mode (default off, audit-logged)
  /context              Context + estimated token usage
  /compact              Compact session context
  /clear                New session (old one stays saved)
  /resume               Resume a saved session
  /doctor               Setup health check   /backup   Export backup
  /exit                 Quit (Ctrl+C stops a reply, Ctrl+D quits)
Anything else is a task for Blanc. Big tasks auto-create helper sub-agents."""


def estimate_tokens(text):
    return max(1, len(str(text)) // 4)


class Session:
    """Saved terminal session: workspace/sessions/<id>.json"""

    def __init__(self, folder=None, session_id=None):
        self.folder = Path(folder or (DEFAULT_WORKSPACE / "sessions"))
        self.folder.mkdir(parents=True, exist_ok=True)
        self.id = session_id or time.strftime("%Y%m%d-%H%M%S")
        self.messages = []  # [{role, content}]
        self.mode = "normal"
        self.tokens = 0

    @property
    def path(self):
        return self.folder / f"{self.id}.json"

    def add(self, role, content):
        self.messages.append({"role": role, "content": str(content)})
        self.tokens += estimate_tokens(content)
        self.save()

    def save(self):
        self.path.write_text(json.dumps(
            {"id": self.id, "mode": self.mode, "tokens": self.tokens,
             "messages": self.messages}, ensure_ascii=False, indent=1),
            encoding="utf-8")

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        sess = cls(folder=Path(path).parent, session_id=data["id"])
        sess.messages = data.get("messages", [])
        sess.mode = data.get("mode", "normal")
        sess.tokens = int(data.get("tokens", 0))
        return sess

    @classmethod
    def list_saved(cls, folder=None):
        folder = Path(folder or (DEFAULT_WORKSPACE / "sessions"))
        if not folder.exists():
            return []
        return sorted(folder.glob("*.json"), reverse=True)

    def compact(self, keep=6):
        if len(self.messages) <= keep:
            return "Context is already small."
        dropped = self.messages[:-keep]
        summary = "Earlier context summary: " + " | ".join(
            f"{m['role']}: {m['content'][:90]}" for m in dropped[-8:])
        self.messages = [{"role": "system", "content": summary}] + self.messages[-keep:]
        self.save()
        return f"Compacted: {len(dropped)} old messages folded into a summary."


def _enable_history():
    try:
        import readline
        hist = Path.home() / ".blanc_history"
        if hist.exists():
            readline.read_history_file(str(hist))
        readline.set_history_length(500)
        import atexit
        atexit.register(lambda: readline.write_history_file(str(hist)))
        return True
    except Exception:
        return False  # Windows without pyreadline: history simply off


def write_env_key(env_path, values):
    """Write key=value pairs to .env, preserving other lines. Masked echo only."""
    env_path = Path(env_path)
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    seen = set()
    out = []
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key in values:
            out.append(f"{key}={values[key]}")
            seen.add(key)
        else:
            out.append(line)
    for key, val in values.items():
        if key not in seen:
            out.append(f"{key}={val}")
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return env_path


PROVIDER_CHOICES = [
    ("gemini", "Gemini (free key: aistudio.google.com/apikey)", "GEMINI_API_KEY", "GEMINI_MODEL"),
    ("groq", "Groq (free key: console.groq.com/keys)", "GROQ_API_KEY", "GROQ_MODEL"),
    ("openrouter", "OpenRouter (openrouter.ai/keys)", "OPENROUTER_API_KEY", "OPENROUTER_MODEL"),
    ("nvidia", "NVIDIA (build.nvidia.com)", "NVIDIA_API_KEY", "NVIDIA_MODEL"),
    ("openai", "OpenAI (platform.openai.com)", "OPENAI_API_KEY", "OPENAI_MODEL"),
    ("custom", "Custom OpenAI-compatible API", "CUSTOM_API_KEY", "CUSTOM_MODEL"),
]


def run_setup_wizard(input_fn=input, getpass_fn=getpass.getpass, env_path=None):
    """First-run wizard. The key is typed hidden, saved only to .env,
    never echoed, never sent anywhere except the provider itself."""
    env_path = Path(env_path or (BASE_DIR / ".env"))
    print("Blanc setup")
    print("Pick a provider:")
    for i, (_, label, _, _) in enumerate(PROVIDER_CHOICES, 1):
        print(f"  {i}. {label}")
    try:
        pick = input_fn("Number [1]: ").strip() or "1"
        pid, label, key_env, model_env = PROVIDER_CHOICES[int(pick) - 1]
    except (ValueError, IndexError):
        print("Invalid choice. Run setup again.")
        return 1
    values = {}
    if pid == "custom":
        base = input_fn("Base URL (e.g. https://api.example.com/v1): ").strip()
        values["CUSTOM_BASE_URL"] = base
        values["CUSTOM_NAME"] = input_fn("Provider name [Custom]: ").strip() or "Custom"
    key = getpass_fn(f"Paste your {pid} API key (hidden, saved only to .env): ").strip()
    if not key:
        print("No key entered. Setup cancelled, nothing saved.")
        return 1
    values[key_env] = key
    values["BLANC_PROVIDERS"] = pid
    write_env_key(env_path, values)
    print(f"Saved to .env (key masked: ****{key[-4:]}). Fetching model list...")
    model = _fetch_and_pick(pid, key, values.get("CUSTOM_BASE_URL", ""),
                            input_fn=input_fn)
    if model:
        write_env_key(env_path, {model_env: model})
        print(f"Model saved: {model}")
    print("Setup done. Start Blanc:  python blanc.py")
    return 0


def _fetch_and_pick(pid, key, custom_base="", input_fn=input):
    try:
        import blanc_settings
        preset = blanc.PRESETS.get(pid, {})
        base = custom_base or preset.get("base_url", "")
        result = blanc_settings.fetch_models({"base_url": base, "api_key": key})
    except Exception as exc:
        print(f"Model fetch failed ({exc}). Default model will be used.")
        return ""
    if not result.get("ok") or not result.get("models"):
        print(f"Model fetch: {result.get('message', 'no models returned')}. "
              "Default model will be used. A model list can load with a wrong "
              "key, so the first real chat is the true key test.")
        return ""
    models = result["models"]
    print(f"{len(models)} models found:")
    for i, name in enumerate(models[:30], 1):
        print(f"  {i}. {name}")
    if len(models) > 30:
        print(f"  ... and {len(models) - 30} more (type the exact name to pick one)")
    pick = input_fn("Pick number or type model name [1]: ").strip() or "1"
    if pick.isdigit() and 1 <= int(pick) <= len(models):
        return models[int(pick) - 1]
    return pick


class Terminal:
    def __init__(self, mode="normal", demo=False, resume=False,
                 input_fn=input, out=None):
        self.input_fn = input_fn
        self.out = out or sys.stdout
        load_env()
        self.env = dict(os.environ)
        self.demo = demo
        self.memory = MemoryStore(DEFAULT_DB)
        self.gate = (ApprovalGate(approver=lambda desc: False) if demo
                     else make_gate(env=self.env))
        self.tools = Tools(DEFAULT_WORKSPACE, self.memory, self.gate, env=self.env)
        self.tools.preview_hook = self._diff_preview
        if demo:
            self.chain = None
            brain = MockProvider()
            if not hasattr(brain, "chat_stream"):
                brain.chat_stream = lambda m, t, on_token=None: self._mock_stream(brain, m, t, on_token)
        else:
            self.chain = ProviderChain(build_providers(self.env))
            brain = self.chain
        self.agent = BlancAgent(brain, self.tools, self.memory, mode=mode, verbose=False)
        self.session = Session()
        self.session.mode = mode
        if resume:
            saved = Session.list_saved()
            if saved:
                self.session = Session.load(saved[0])
                self.agent.mode = self.session.mode
        self.scheduler = self.tools._get_scheduler()

    def print(self, text=""):
        print(text, file=self.out)

    @staticmethod
    def _mock_stream(brain, messages, tools, on_token):
        msg = brain.chat(messages, tools)
        if on_token and msg.get("content"):
            for word in str(msg["content"]).split(" "):
                on_token(word + " ")
        return msg

    def _diff_preview(self, path, preview):
        self.print(f"  [diff] {path}\n{preview}")

    # ------------------------------------------------------------ commands
    def handle_command(self, text):
        """Return True if handled as a slash command."""
        if not text.startswith("/"):
            return False
        parts = text.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        if cmd == "/help":
            self.print(HELP)
        elif cmd in ("/exit", "/quit"):
            raise EOFError
        elif cmd == "/setup":
            run_setup_wizard(input_fn=self.input_fn)
            load_env()
            self.env = dict(os.environ)
            if self.chain is not None:
                self.chain.providers = build_providers(self.env)
        elif cmd == "/model":
            self._cmd_model(arg)
        elif cmd == "/models":
            self._cmd_models()
        elif cmd == "/mode":
            if arg in MODES:
                self.agent.mode = arg
                self.session.mode = arg
                self.session.save()
                self.print(f"Mode: {arg}")
            else:
                self.print("Modes: " + ", ".join(MODES))
        elif cmd == "/agents":
            import blanc_specialists
            for name, role in blanc_specialists.SPECIALISTS.items():
                self.print(f"  {name:<15} {role}")
            self.print("Blanc is the boss. Big tasks auto-create named helpers.")
        elif cmd == "/parallel":
            tasks = [t.strip() for t in arg.split("|") if t.strip()]
            if not tasks:
                self.print("Use: /parallel first task | second task")
            elif self.chain is None:
                self.print("Parallel sub-agents need a real API key (demo mode).")
            else:
                self.print(f"Running {len(tasks)} sub-agents in parallel...")
                self.print(blanc.run_parallel_tasks(
                    self.chain, self.tools, self.memory, self.agent.mode, tasks))
        elif cmd == "/memory":
            self.print(self.tools.search_memory(arg) if arg else "Use: /memory <word>")
        elif cmd == "/forget":
            self.print(self.tools.forget_memory(int(arg)) if arg.isdigit() else "Use: /forget <id>")
        elif cmd == "/correct":
            bits = arg.split(maxsplit=1)
            self.print(self.tools.correct_memory(int(bits[0]), bits[1])
                       if len(bits) == 2 and bits[0].isdigit() else "Use: /correct <id> <new text>")
        elif cmd == "/goals":
            self.print(self.tools.list_goals())
        elif cmd == "/reminders":
            self.print(self.tools.list_reminders())
        elif cmd == "/tools":
            names = [t["function"]["name"] for t in blanc._all_tool_schemas()]
            self.print(f"{len(names)} tools: " + ", ".join(names))
        elif cmd == "/connectors":
            self.print(self.tools.connector_status(arg))
        elif cmd == "/bugbounty":
            self._cmd_bugbounty()
        elif cmd == "/trade":
            self.print(self.tools.paper_report())
        elif cmd == "/voice":
            self.print("Terminal build is text-first. Voice notes can be created "
                       "by asking Blanc (edge-tts required). Live mic call is not "
                       "part of the terminal build.")
        elif cmd == "/permission":
            if arg in ("on", "off"):
                self.gate.set_full_permission(arg == "on")
                self.print(f"Full Permission Mode: {arg} (audit log on; hard safety lines stay)")
            else:
                state = "on" if self.gate.full_permission_enabled() else "off"
                self.print(f"Full Permission Mode: {state}. Use /permission on|off")
        elif cmd == "/context":
            self.print(f"Session {self.session.id} | mode {self.agent.mode} | "
                       f"messages {len(self.session.messages)} | "
                       f"estimated tokens ~{self.session.tokens}")
        elif cmd == "/compact":
            self.print(self.session.compact())
        elif cmd == "/clear":
            self.session = Session()
            self.session.mode = self.agent.mode
            self.print(f"New session {self.session.id}. Old session stays saved; /resume brings it back.")
        elif cmd == "/resume":
            self._cmd_resume(arg)
        elif cmd == "/doctor":
            blanc.run_doctor()
            try:
                import blanc_selfheal
                report = blanc_selfheal.run_on_settings_save()
                if not report.get("skipped"):
                    self.print(f"Self-healing health: {report['score']}")
            except Exception as exc:
                self.print(f"Self-healing check failed: {exc}")
        elif cmd == "/backup":
            self.print(self.tools.export_backup())
        else:
            self.print(f"Unknown command {cmd}. Type /help")
        return True

    def _cmd_model(self, arg):
        if self.chain is None or not self.chain.providers:
            self.print("Demo mode: mock brain, no model. Run /setup for a real key.")
            return
        current = self.chain.providers[0]
        if not arg:
            self.print("Providers: " + ", ".join(
                f"{p.name} ({p.model})" for p in self.chain.providers))
            self.print("Switch: /model <name>   Fetch list: /models")
            return
        current.model = arg
        self.print(f"Model switched for this session: {current.name} / {arg}")

    def _cmd_models(self):
        if self.chain is None or not self.chain.providers:
            self.print("No provider key yet. Run /setup first.")
            return
        provider = self.chain.providers[0]
        model = _fetch_and_pick(provider.name, provider.api_key,
                                provider.base_url, input_fn=self.input_fn)
        if model:
            provider.model = model
            self.print(f"Model selected: {model} (this session; /setup saves it to .env)")

    def _cmd_resume(self, arg):
        saved = Session.list_saved()
        if not saved:
            self.print("No saved sessions yet.")
            return
        if arg.isdigit() and 1 <= int(arg) <= len(saved):
            self.session = Session.load(saved[int(arg) - 1])
            self.agent.mode = self.session.mode
            self.print(f"Resumed session {self.session.id} "
                       f"({len(self.session.messages)} messages, mode {self.session.mode}).")
            return
        self.print("Saved sessions:")
        for i, path in enumerate(saved[:15], 1):
            self.print(f"  {i}. {path.stem}")
        self.print("Resume: /resume <number>")

    def _cmd_bugbounty(self):
        import blanc_gate
        cap = blanc_gate.MailCap(DEFAULT_WORKSPACE / "bugbounty" / "mail-cap.json")
        status = cap.status()
        self.print("Bug bounty discipline (code-enforced):")
        self.print("  Scope lock: out-of-scope always wins; govt/IIT need written "
                   "permission; Shopify never.")
        self.print("  7-question gate: " + ", ".join(blanc_gate.GATE_QUESTIONS))
        self.print("  Dedupe: minimum 3 recorded sources.")
        self.print("  Validity brake: duplicate+N/A over 30% (5+ outcomes) halts sending.")
        self.print(f"  Mail cap today: {status['sent']}/{status['cap']} sent, "
                   f"{status['bounced']} bounced, {status['remaining']} remaining. "
                   f"{status['reason']}")
        self.print(self.tools.bb_list_reported(limit=10))

    # ------------------------------------------------------------ main loop
    def ask(self, text):
        self.session.add("user", text)
        self.print("\nBlanc: ", )
        streamed = {"any": False}

        def on_token(piece):
            streamed["any"] = True
            self.out.write(piece)
            self.out.flush()

        try:
            answer = self.agent.run(text, on_token=on_token)
        except KeyboardInterrupt:
            self.print("\n[stopped] Reply interrupted. Session saved; ask again when ready.")
            return ""
        if not streamed["any"]:
            self.out.write(str(answer))
        used = f"  [{self.chain.last_used}]" if self.chain and self.chain.last_used else ""
        self.print(f"\n{used}  ~{estimate_tokens(answer)} tokens\n")
        self.session.add("assistant", answer)
        return answer

    def run(self):
        _enable_history()
        self.print("Blanc - terminal personal AI agent")
        if self.demo:
            self.print("Demo mode: mock brain, no API key needed. /help for commands.")
        elif self.chain is not None and self.chain.providers:
            self.print("Providers: " + ", ".join(
                f"{p.name} ({p.model})" for p in self.chain.providers)
                + f" | Mode: {self.agent.mode} | Session: {self.session.id}")
        else:
            self.print("No API key found. Run /setup (key goes only to .env), "
                       "or restart with --demo to test without a key.")
        self.print("Hello, how can I help you today?  (/help, /exit)\n")
        if self.scheduler is not None:
            try:
                self.scheduler.start(interval_seconds=30)
            except Exception:
                pass
        try:
            while True:
                try:
                    text = self.input_fn("You: ").strip()
                except KeyboardInterrupt:
                    self.print("\n[Ctrl+C] Type /exit to quit, or keep typing.")
                    continue
                except EOFError:
                    break
                if not text:
                    continue
                try:
                    if self.handle_command(text):
                        continue
                except EOFError:
                    break
                except KeyboardInterrupt:
                    self.print("\n[stopped]")
                    continue
                if self.chain is not None and not self.chain.providers:
                    self.print("No API key yet. Run /setup first.")
                    continue
                try:
                    self.ask(text)
                except Exception as exc:
                    self.print(f"\nError: {exc}\n")
        finally:
            if self.scheduler is not None:
                try:
                    self.scheduler.stop()
                except Exception:
                    pass
            self.session.save()
            self.memory.close()
        self.print("Goodbye.")
        return 0


def run_terminal(mode="normal", demo=False, resume=False):
    return Terminal(mode=mode, demo=demo, resume=resume).run()


def run_headless(prompt, mode="normal", demo=False):
    """One prompt, print the answer, exit. For scripts."""
    term = Terminal(mode=mode, demo=demo)
    try:
        if term.chain is not None and not term.chain.providers:
            print("No API key found. Run: python blanc.py --setup")
            return 1
        term.ask(prompt)
        return 0
    finally:
        term.memory.close()

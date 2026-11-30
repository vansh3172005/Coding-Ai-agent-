# pyrefly: ignore [missing-import]
import ollama
import time
import json
import os
import re
import sys
import argparse
from tools import FileTools


# ============================
# ANSI COLORS FOR TERMINAL
# ============================
class Colors:
    """ANSI color codes for terminal output."""
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"

    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    WHITE = "\033[97m"

    @staticmethod
    def step(num, total, label):
        return f"{Colors.DIM}[{num}/{total}]{Colors.RESET} {Colors.BOLD}{label}{Colors.RESET}"

    @staticmethod
    def error(msg):
        return f"{Colors.RED}{Colors.BOLD}[FAIL] {msg}{Colors.RESET}"

    @staticmethod
    def success(msg):
        return f"{Colors.GREEN}{Colors.BOLD}[OK] {msg}{Colors.RESET}"

    @staticmethod
    def info(msg):
        return f"{Colors.CYAN}[INFO] {msg}{Colors.RESET}"

    @staticmethod
    def warn(msg):
        return f"{Colors.YELLOW}[WARN] {msg}{Colors.RESET}"


# ============================
# DANGEROUS COMMAND BLOCKLIST
# ============================
# Only block patterns that are genuinely destructive.
# Safe usage of subprocess, os.system, etc. is perfectly fine.
DANGEROUS_PATTERNS = [
    # Filesystem destruction
    (r'\brm\s+-r[f\s].*[/\\]', "recursive delete on root/system paths"),
    (r'\brm\s+-rf\s+[/~]', "rm -rf on root or home"),
    (r'\brmdir\s+/[sq]', "Windows recursive directory delete"),
    (r'\bdel\s+/[sfq].*[A-Z]:\\', "Windows del on system drive"),
    (r'\bformat\s+[a-zA-Z]:', "disk format command"),
    (r'\bmkfs\.', "filesystem format command"),
    # Fork bombs
    (r':\(\)\s*\{.*:\|:.*\}\s*;?\s*:', "bash fork bomb"),
    (r'\bfork\s*\(\s*\)\s*while', "fork bomb loop"),
    # Reverse shells and remote code execution
    (r'\b(nc|ncat|netcat)\s+.*-e\s+.*(sh|bash|cmd)', "reverse shell via netcat"),
    (r'\bbash\s+-i\s+>&?\s*/dev/tcp/', "bash reverse shell"),
    (r'\bcurl\s+.*\|\s*(ba)?sh\b', "piped remote code execution (curl|sh)"),
    (r'\bwget\s+.*\|\s*(ba)?sh\b', "piped remote code execution (wget|sh)"),
    (r'\bpowershell\s+.*-e(nc|ncodedcommand)\s', "encoded powershell execution"),
    # Privilege escalation
    (r'\bchmod\s+[0-7]*777\s+/', "chmod 777 on root paths"),
    (r'\bchown\s+root\b', "changing ownership to root"),
    # Crypto mining
    (r'\b(xmrig|minerd|cgminer|bfgminer|cpuminer)\b', "crypto miner"),
    # Registry/system destruction (Windows)
    (r'\breg\s+delete\s+HK(LM|CR)\b', "Windows registry deletion"),
    (r'\bbcdedit\s+/delete', "boot configuration deletion"),
    # Raw disk writes
    (r'\bdd\s+if=.*of=/dev/', "raw disk write"),
    # Environment destruction
    (r'\benv\s+.*-i\s+/bin/', "environment wipe"),
]


# ============================
# MEMORY SYSTEM
# ============================
class ProjectMemory:
    def __init__(self, filename="state.json"):
        self.filename = filename
        if not os.path.exists(self.filename):
            self.save_state({
                "plan": "",
                "code": "",
                "review": "",
                "history": [],
                "summary": ""
            })

    def load_state(self):
        try:
            with open(self.filename, 'r') as f:
                return json.load(f)
        except (json.JSONDecodeError, FileNotFoundError):
            default = {"plan": "", "code": "", "review": "", "history": [], "summary": ""}
            self.save_state(default)
            return default

    def save_state(self, data):
        with open(self.filename, 'w') as f:
            json.dump(data, f, indent=4)

    def update_field(self, field, value):
        data = self.load_state()
        data[field] = value
        self.save_state(data)

    def append_history(self, entry):
        data = self.load_state()
        data["history"].append(entry)
        self.save_state(data)

    def reset(self):
        """Reset all state to defaults."""
        self.save_state({
            "plan": "",
            "code": "",
            "review": "",
            "history": [],
            "summary": ""
        })


# ============================
# MASTER BRAIN
# ============================
class MasterBrain:
    def __init__(self):
        self.master_model = "llama3.2"

        self.workers = {
            "coding": "qwen2.5-coder:1.5b",  # Must match an installed model (ollama list)
            "testing": "llama3.2:1b",         # 1b variant — 3b crashes when GPU is held by Antigravity
            "planning": "llama3.2:1b",        # 1b variant — same reason
            "admin": "tinyllama:1.1b"         # Lightweight: only for summarization
        }

        self.memory = ProjectMemory()
        self.tools = FileTools()
        self.log_file = "agent_activity.log"
        self.ocr_context = ""  # OCR document text, if any

    # ----------------------------
    # SAFETY VALIDATION (BLOCKLIST)
    # ----------------------------
    def validate_code_safety(self):
        """Scan generated code for genuinely dangerous patterns.
        Uses a BLOCKLIST approach: only flag destructive commands.
        Safe usage of subprocess, os.system, etc. is allowed."""
        violations = []

        for root, _, files in os.walk(self.tools.base_path):
            for file in files:
                path = os.path.join(root, file)
                try:
                    with open(path, "r", encoding="utf-8", errors="ignore") as f:
                        content = f.read()
                except Exception:
                    continue

                for pattern, description in DANGEROUS_PATTERNS:
                    if re.search(pattern, content, re.IGNORECASE):
                        violations.append(f"  {file}: {description}")

        if violations:
            return "Dangerous code detected:\n" + "\n".join(violations)
        return "OK"

    # ----------------------------
    # LOGGING
    # ----------------------------
    def log_interaction(self, role, model, prompt, response):
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        entry = (
            f"\n[{timestamp}] ROLE: {role.upper()} | MODEL: {model}\n"
            f"PROMPT:\n{prompt}\n\n"
            f"RESPONSE:\n{response}\n"
            f"{'=' * 80}\n"
        )

        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(entry)

    # ----------------------------
    # AGENT DISPATCH
    # ----------------------------
    def delegate(self, role, task_description):
        model = self.workers.get(role, self.master_model)

        print(f"\n  {Colors.MAGENTA}> Dispatching -> {role.upper()}{Colors.RESET} {Colors.DIM}({model}){Colors.RESET}")

        if role == "coding":
            system_content = (
                "You are a coding specialist. You can write code in ANY programming language.\n"
                "STRICT RULES:\n"
                "- Output ONLY valid JSON\n"
                "- NO markdown, NO explanations, NO comments outside code\n"
                "- You can use ANY programming language: Python, JavaScript, Java, C, C++, Go, Ruby, Rust, etc.\n"
                "- Pick the language that best fits the request, or use the language the user specified.\n"
                "- For Python: include all needed imports. Use only standard library unless specified.\n"
                "- For Java: put each class in its own file. The filename MUST match the public class name.\n"
                "- For JavaScript: use Node.js compatible code.\n"
                "- DO NOT include a run.sh file. Just provide the source code files.\n"
                "- Format EXACTLY as this JSON:\n"
                '{"files": ['
                '{"name": "solution.py", "content": "def binary_search(arr, target):\\n    left, right = 0, len(arr) - 1\\n    while left <= right:\\n        mid = (left + right) // 2\\n        if arr[mid] == target:\\n            return mid\\n        elif arr[mid] < target:\\n            left = mid + 1\\n        else:\\n            right = mid - 1\\n    return -1\\n\\nprint(binary_search([1,2,3,4,5], 3))"}'
                ']}\n'
                "- Escape newlines in content as \\n\n"
                "- Escape quotes in content as \\\"\n"
                "- The code must be complete and runnable — include a main/entry point with example usage.\n"
                "- Web servers MUST bind to 0.0.0.0\n"
            )
        elif role == "planning":
            system_content = (
                "You are a planning specialist. Your job is to break down coding requests into clear, actionable steps.\n"
                "RULES:\n"
                "- Be concise and specific\n"
                "- Specify which programming language to use\n"
                "- List the files that need to be created\n"
                "- Describe the algorithm or approach briefly\n"
                "- If the user doesn't specify a language, default to Python\n"
                "- Output a short plan (3-8 lines), not an essay\n"
                "- Do NOT write code, only describe what to code\n"
            )
        elif role == "testing":
            system_content = (
                "You are a code review specialist. Analyze the execution output.\n"
                "- If it succeeded, briefly confirm what it did\n"
                "- If it failed, explain what went wrong and suggest a fix\n"
                "- Be concise (2-4 sentences)\n"
            )
        else:
            system_content = f"You are a {role} specialist. Be precise and concise."

        try:
            response = ollama.chat(
                model=model,
                messages=[
                    {"role": "system", "content": system_content},
                    {"role": "user", "content": task_description}
                ],
                # num_gpu=0 forces CPU-only inference so Ollama doesn't
                # compete with Antigravity for VRAM.
                # num_ctx/num_predict kept at 2048 to avoid runner crashes on CPU.
                options={"num_ctx": 2048, "num_predict": 2048, "num_gpu": 0}
            )

            content = response["message"]["content"].strip()

            self.log_interaction(role, model, task_description, content)

            if role in ["planning", "coding", "testing"]:
                field_map = {
                    "planning": "plan",
                    "coding": "code",
                    "testing": "review"
                }
                self.memory.update_field(field_map[role], content)

            return content

        except Exception as e:
            error_msg = f"ERROR in {role}: {str(e)}"
            self.log_interaction(role, model, task_description, error_msg)
            return error_msg

    # ----------------------------
    # JSON VALIDATION + RETRY
    # ----------------------------
    def generate_valid_code(self, plan_with_context):
        code = self.delegate("coding", plan_with_context)

        # If the model itself errored (not found, connection refused, etc.),
        # bail out immediately instead of retrying JSON parse on an error string.
        if code.startswith("ERROR in "):
            print(f"  {Colors.error(code)}")
            return None

        for attempt in range(3):
            status = self.tools.write_multiple_files(code)

            if "Error" not in status:
                print(f"  {Colors.success(status)}")
                return code

            print(f"  {Colors.warn(f'JSON invalid → retry {attempt + 1}/3')}")
            print(f"    {Colors.DIM}{status}{Colors.RESET}")

            retry_prompt = (
                "Your previous response was not valid JSON. Fix it.\n\n"
                "STRICT RULES:\n"
                "- Output ONLY valid JSON, nothing else\n"
                "- Format: {\"files\": [{\"name\": \"filename.ext\", \"content\": \"code here\"}]}\n"
                "- Escape newlines as \\n, quotes as \\\"\n"
                "- DO NOT include run.sh\n\n"
                f"Fix this:\n{code}"
            )
            code = self.delegate("coding", retry_prompt)

            # Also check retries for model errors
            if code.startswith("ERROR in "):
                print(f"  {Colors.error(code)}")
                return None

        return None

    # ----------------------------
    # MEMORY MANAGEMENT
    # ----------------------------
    def condense_context(self):
        data = self.memory.load_state()
        history = data.get("history", [])

        if len(history) > 3:
            print(f"\n  {Colors.info('Condensing context memory...')}")
            history_text = json.dumps(history, indent=2)
            prompt = (
                "Summarize the following project history into a concise state "
                "of the world so we don't forget past progress:\n" + history_text
            )
            summary = self.delegate("admin", prompt)

            data["summary"] = data.get("summary", "") + "\n" + summary
            data["history"] = history[-1:]
            self.memory.save_state(data)

    # ----------------------------
    # MAIN PIPELINE
    # ----------------------------
    def process_request(self, user_input):
        total_steps = 6
        print(f"\n{'=' * 60}")
        print(f"  {Colors.BOLD}{Colors.BLUE}MASTER REQUEST:{Colors.RESET} {user_input}")
        print(f"{'=' * 60}")

        try:
            state = self.memory.load_state()
            summary = state.get("summary", "")

            # Prepend OCR context if available
            if self.ocr_context:
                user_input_full = f"[Document Context from OCR]:\n{self.ocr_context}\n\n[User Request]:\n{user_input}"
            else:
                user_input_full = user_input

            # STEP 1: PLAN
            print(f"\n{Colors.step(1, total_steps, 'Planning')}")
            if summary:
                plan_prompt = f"Background Context:\n{summary}\n\nNew Request:\n{user_input_full}"
            else:
                plan_prompt = user_input_full

            plan = self.delegate("planning", plan_prompt)

            # Only fail on actual LLM errors, not on short but valid plans
            if plan.startswith("ERROR in "):
                print(f"  {Colors.error('Planning failed — retrying...')}")
                # Retry once with a simpler prompt
                plan = self.delegate("planning", f"Create a simple coding plan for: {user_input}")
                if plan.startswith("ERROR in "):
                    return {"error": f"Planning failed: {plan}"}

            print(f"  {Colors.DIM}Plan: {plan[:120]}...{Colors.RESET}")

            # STEP 2: CLEAN WORKSPACE
            print(f"\n{Colors.step(2, total_steps, 'Preparing workspace')}")
            clean_status = self.tools.clean_workspace()
            print(f"  {Colors.info(clean_status)}")

            # STEP 3: CODE GENERATION
            print(f"\n{Colors.step(3, total_steps, 'Generating code')}")
            time.sleep(0.5)

            if summary:
                code_prompt = f"State of the World:\n{summary}\n\nWrite code based on this plan:\n{plan}"
            else:
                code_prompt = f"Write code based on this plan:\n{plan}"

            code = self.generate_valid_code(code_prompt)

            if not code:
                return {"error": "Failed to generate valid code after 3 retries"}

            # STEP 4: VALIDATE CODE SAFETY
            print(f"\n{Colors.step(4, total_steps, 'Safety check')}")
            safety = self.validate_code_safety()
            if safety != "OK":
                print(f"  {Colors.error(safety)}")
                return {"error": safety}
            print(f"  {Colors.success('Code is safe')}")

            # STEP 5: EXECUTE
            print(f"\n{Colors.step(5, total_steps, 'Executing')}")
            result = self.tools.smart_run()
            print(f"  {result}")

            # SELF-HEAL on error
            if "Error" in result:
                print(f"\n  {Colors.warn('Self-heal triggered...')}")
                fix_prompt = (
                    "Fix the runtime error. Return ONLY JSON.\n"
                    "Format: {\"files\": [{\"name\": \"file.ext\", \"content\": \"fixed code\"}]}\n\n"
                    f"Error:\n{result}\n\nOriginal Code:\n{code}"
                )
                fixed_code = self.delegate("coding", fix_prompt)
                status = self.tools.write_multiple_files(fixed_code)

                if "Error" in status:
                    return {"error": f"Auto-fix failed: {status}"}

                result = self.tools.smart_run()
                print(f"  {result}")

            # STEP 6: REVIEW
            print(f"\n{Colors.step(6, total_steps, 'Reviewing')}")
            review = self.delegate("testing", f"Review this execution output:\n{result}")
            print(f"  {Colors.DIM}{review[:200]}{Colors.RESET}")

            # SAVE HISTORY
            self.memory.append_history({
                "input": user_input,
                "output": result
            })

            # MEMORY MANAGEMENT
            self.condense_context()

            return {
                "status": "success",
                "plan": plan,
                "execution_output": result,
                "review": review
            }

        except Exception as e:
            return {"error": str(e)}


# ============================
# OCR INTEGRATION
# ============================
def load_ocr_context(filepath):
    """Load OCR text from an image or PDF file."""
    try:
        import easyocr
    except ImportError:
        print(Colors.warn("easyocr not installed. Installing..."))
        import subprocess
        subprocess.run([sys.executable, "-m", "pip", "install", "easyocr"], check=True)
        import easyocr

    try:
        reader = easyocr.Reader(["en"], gpu=False)
        results = reader.readtext(filepath)
        text = "\n".join([r[1] for r in results])
        return text.strip()
    except Exception as e:
        print(Colors.error(f"OCR failed: {e}"))
        return ""


def scan_documents_folder(folder="documents"):
    """Scan the documents folder and OCR all images/PDFs found."""
    folder = os.path.abspath(folder)
    if not os.path.exists(folder):
        return ""

    supported_exts = {".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".tif", ".webp", ".pdf"}
    all_text = []

    for file in os.listdir(folder):
        _, ext = os.path.splitext(file)
        if ext.lower() in supported_exts:
            filepath = os.path.join(folder, file)
            print(Colors.info(f"OCR reading: {file}"))
            text = load_ocr_context(filepath)
            if text:
                all_text.append(f"--- {file} ---\n{text}")

    return "\n\n".join(all_text)


# ============================
# ENTRY POINT
# ============================
def main():
    parser = argparse.ArgumentParser(
        description="AI Agent System — Multi-language code generation with LLM orchestration",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python master_agent.py                                    # Interactive mode\n"
            "  python master_agent.py --request \"binary search in python\" # Single request\n"
            "  python master_agent.py --test                             # Run test suite\n"
            "  python master_agent.py --ocr image.png --request \"explain\" # OCR + request\n"
            "  python master_agent.py --clean                            # Reset workspace\n"
        )
    )
    parser.add_argument("--request", "-r", type=str, help="Single request to process (non-interactive)")
    parser.add_argument("--ocr", type=str, help="Path to image/document for OCR text extraction")
    parser.add_argument("--ocr-dir", action="store_true", help="Scan documents/ folder for OCR")
    parser.add_argument("--test", action="store_true", help="Run the test suite")
    parser.add_argument("--clean", action="store_true", help="Clean workspace and reset state")
    parser.add_argument(
        "--coding-model", type=str, default=None,
        help="Override the coding model (e.g., qwen2.5-coder:1.5b)"
    )
    parser.add_argument(
        "--planning-model", type=str, default=None,
        help="Override the planning model (e.g., llama3.2)"
    )

    args = parser.parse_args()

    # --test: run test suite
    if args.test:
        try:
            from test_master_agent import run_tests
            run_tests()
        except ImportError:
            print(Colors.error("test_master_agent.py not found. Create it first."))
            sys.exit(1)
        return

    # --clean: reset everything
    if args.clean:
        brain = MasterBrain()
        brain.tools.clean_workspace()
        brain.memory.reset()
        print(Colors.success("Workspace cleaned and state reset."))
        return

    # Initialize brain
    brain = MasterBrain()

    # Model overrides
    if args.coding_model:
        brain.workers["coding"] = args.coding_model
    if args.planning_model:
        brain.workers["planning"] = args.planning_model

    # OCR processing
    if args.ocr:
        if not os.path.exists(args.ocr):
            print(Colors.error(f"File not found: {args.ocr}"))
            sys.exit(1)
        print(Colors.info(f"Processing OCR: {args.ocr}"))
        brain.ocr_context = load_ocr_context(args.ocr)
        if brain.ocr_context:
            print(Colors.success(f"OCR extracted {len(brain.ocr_context)} characters"))
        else:
            print(Colors.warn("OCR produced no text"))

    if args.ocr_dir:
        print(Colors.info("Scanning documents/ folder..."))
        brain.ocr_context = scan_documents_folder()
        if brain.ocr_context:
            print(Colors.success(f"OCR extracted {len(brain.ocr_context)} characters from documents/"))

    # --request: single request mode
    if args.request:
        result = brain.process_request(args.request)
        print(f"\n{'=' * 60}")
        print(f"  {Colors.BOLD}FINAL OUTPUT{Colors.RESET}")
        print(f"{'=' * 60}")
        print(json.dumps(result, indent=2))
        return

    # Interactive mode (default)
    print(f"\n{Colors.BOLD}{Colors.CYAN}+==========================================+{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.CYAN}|   AI Agent System -- Interactive Mode    |{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.CYAN}+==========================================+{Colors.RESET}")
    print(f"{Colors.DIM}  Models: planning={brain.workers['planning']}, coding={brain.workers['coding']}{Colors.RESET}")
    print(f"{Colors.DIM}  Type 'exit' to quit, 'clean' to reset workspace{Colors.RESET}\n")

    while True:
        try:
            user_input = input(f"{Colors.BOLD}Enter request:{Colors.RESET} ")
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break

        if not user_input.strip():
            continue

        if user_input.lower() == "exit":
            break

        if user_input.lower() == "clean":
            brain.tools.clean_workspace()
            brain.memory.reset()
            print(Colors.success("Workspace cleaned and state reset."))
            continue

        result = brain.process_request(user_input)

        print(f"\n{'=' * 60}")
        print(f"  {Colors.BOLD}FINAL OUTPUT{Colors.RESET}")
        print(f"{'=' * 60}")
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
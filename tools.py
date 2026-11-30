import os
import subprocess
import json
import py_compile
import shutil
import glob
import sys


class FileTools:
    def __init__(self, base_path="workspace"):
        self.base_path = os.path.abspath(base_path)
        os.makedirs(self.base_path, exist_ok=True)
        self.execution_timeout = 30  # seconds

    # ============================
    # WORKSPACE CLEANUP
    # ============================
    def clean_workspace(self):
        """Remove all files from workspace before a new code generation run.
        Prevents stale files from prior runs from poisoning syntax checks and execution."""
        try:
            for item in os.listdir(self.base_path):
                item_path = os.path.join(self.base_path, item)
                if os.path.isfile(item_path):
                    os.remove(item_path)
                elif os.path.isdir(item_path):
                    shutil.rmtree(item_path)
            return "Workspace cleaned"
        except Exception as e:
            return f"Warning: Could not fully clean workspace: {e}"

    # ============================
    # JSON FILE WRITER (ROBUST)
    # ============================
    def write_multiple_files(self, json_content):
        try:
            text = str(json_content).strip()

            # --- Extract JSON if wrapped in markdown ---
            # Handle ```json ... ``` and ``` ... ```
            if "```json" in text:
                text = text.split("```json", 1)[1]
                if "```" in text:
                    text = text.split("```", 1)[0]
            elif "```" in text:
                # Might be wrapped in plain triple backticks
                parts = text.split("```")
                if len(parts) >= 3:
                    text = parts[1]
                    # Strip optional language tag on first line
                    lines = text.split("\n", 1)
                    if len(lines) > 1 and lines[0].strip().isalpha():
                        text = lines[1]

            text = text.strip()

            # Try to extract JSON object if there's surrounding text
            if not text.startswith("{"):
                start = text.find("{")
                end = text.rfind("}")
                if start != -1 and end != -1 and end > start:
                    text = text[start:end + 1]
                else:
                    return "Error: No valid JSON found"

            # Simple auto-repair for truncated JSON
            # Count braces and brackets
            open_braces = text.count("{")
            close_braces = text.count("}")
            open_brackets = text.count("[")
            close_brackets = text.count("]")

            # Fix missing closing brackets/braces
            if open_brackets > close_brackets:
                text = text.rstrip()
                # Check if we need to close a string first
                if text.endswith('"'):
                    text += "}"  # close the last file object
                for _ in range(open_brackets - close_brackets):
                    text += "]"
            if open_braces > close_braces:
                for _ in range(open_braces - close_braces):
                    text += "}"

            # Fix trailing commas before ] or } (common LLM mistake)
            import re
            text = re.sub(r',\s*([}\]])', r'\1', text)

            # Fix single quotes (some LLMs use single quotes for JSON)
            # Only do this if json.loads fails with original text
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                # Try replacing single quotes (careful: only around keys/values, not inside strings)
                try:
                    alt_text = text.replace("'", '"')
                    data = json.loads(alt_text)
                except json.JSONDecodeError:
                    return f"Error: Invalid JSON - could not parse LLM output"

            if "files" not in data or not isinstance(data["files"], list):
                return "Error: Invalid JSON structure - missing 'files' array"

            written_files = []

            for file_entry in data["files"]:
                filename = file_entry.get("name")
                content = file_entry.get("content")

                if not filename or content is None:
                    continue

                # Sanitize filename (prevent path traversal)
                filename = os.path.basename(filename)

                file_path = os.path.join(self.base_path, filename)

                # Fix escaped newlines (LLMs often double-escape)
                content = content.replace("\\n", "\n")
                content = content.replace("\\t", "\t")

                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(content)

                written_files.append(filename)

            if not written_files:
                return "Error: No files written"

            return f"Files created: {', '.join(written_files)}"

        except Exception as e:
            return f"Error writing files: {str(e)}"

    # ============================
    # LANGUAGE DETECTION
    # ============================
    def detect_language(self):
        """Detect the primary programming language from workspace files."""
        files = os.listdir(self.base_path)
        ext_map = {
            ".py": "python",
            ".js": "javascript",
            ".ts": "typescript",
            ".java": "java",
            ".c": "c",
            ".cpp": "cpp",
            ".go": "go",
            ".rs": "rust",
            ".rb": "ruby",
            ".php": "php",
            ".cs": "csharp",
            ".sh": "shell",
            ".html": "html",
            ".kt": "kotlin",
            ".swift": "swift",
            ".r": "r",
            ".R": "r",
        }

        # Count files per language (ignore run.sh)
        lang_count = {}
        for f in files:
            if f == "run.sh":
                continue
            _, ext = os.path.splitext(f)
            lang = ext_map.get(ext)
            if lang:
                lang_count[lang] = lang_count.get(lang, 0) + 1

        if not lang_count:
            return "unknown"

        return max(lang_count, key=lang_count.get)

    # ============================
    # SYNTAX VALIDATION (MULTI-LANGUAGE)
    # ============================
    def check_syntax(self):
        """Check syntax only for the detected language. Skips languages we can't check."""
        errors = []
        language = self.detect_language()

        for root, _, files in os.walk(self.base_path):
            for file in files:
                path = os.path.join(root, file)

                # Python syntax check
                if file.endswith(".py") and language == "python":
                    try:
                        py_compile.compile(path, doraise=True)
                    except py_compile.PyCompileError as e:
                        errors.append(str(e))

                # JavaScript syntax check (if node is available)
                elif file.endswith(".js") and language == "javascript":
                    if shutil.which("node"):
                        try:
                            result = subprocess.run(
                                ["node", "--check", path],
                                capture_output=True, text=True, timeout=10
                            )
                            if result.returncode != 0:
                                errors.append(f"{file}: {result.stderr.strip()}")
                        except (subprocess.TimeoutExpired, Exception):
                            pass  # Skip if check times out

                # Java syntax check — skip (javac compile is part of execution)
                # Other languages — skip (trust the LLM)

        if errors:
            return "Syntax Error(s) Detected:\n" + "\n".join(errors)
        return "OK"

    # ============================
    # SMART RUN — DOCKER + NATIVE FALLBACK
    # ============================
    def smart_run(self):
        try:
            files = os.listdir(self.base_path)

            if not files:
                return "Error: No files in workspace to execute"

            # Syntax validation before running
            syntax_status = self.check_syntax()
            if syntax_status != "OK":
                return syntax_status

            # Fix run.sh line endings if present
            run_sh_path = os.path.join(self.base_path, "run.sh")
            if os.path.exists(run_sh_path):
                try:
                    with open(run_sh_path, "r", encoding="utf-8") as f:
                        content = f.read()
                    with open(run_sh_path, "w", encoding="utf-8", newline="\n") as f:
                        f.write(content.replace("\r\n", "\n"))
                except Exception:
                    pass

            # Try Docker first, fall back to native
            if self._is_docker_available():
                if "run.sh" in files:
                    return self._run_in_container("sh /app/run.sh", detach=True)
                else:
                    return self._run_native()
            else:
                return self._run_native()

        except Exception as e:
            return f"Execution error: {str(e)}"

    # ============================
    # DOCKER AVAILABILITY CHECK
    # ============================
    def _is_docker_available(self):
        """Check if Docker daemon is running and accessible."""
        try:
            result = subprocess.run(
                ["docker", "info"],
                capture_output=True, text=True, timeout=5
            )
            return result.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            return False

    # ============================
    # NATIVE EXECUTION (NO DOCKER)
    # ============================
    def _run_native(self):
        """Execute code natively on the host machine."""
        try:
            language = self.detect_language()
            files = os.listdir(self.base_path)

            # Build the command based on detected language
            cmd = None
            shell_mode = False

            if language == "python":
                # Find the main Python file
                py_files = [f for f in files if f.endswith(".py")]
                main_file = None
                for candidate in ["main.py", "app.py", "run.py", "solution.py"]:
                    if candidate in py_files:
                        main_file = candidate
                        break
                if not main_file and py_files:
                    main_file = py_files[0]
                if main_file:
                    cmd = [sys.executable, main_file]

            elif language == "javascript":
                js_files = [f for f in files if f.endswith(".js")]
                main_file = None
                for candidate in ["main.js", "app.js", "index.js", "solution.js"]:
                    if candidate in js_files:
                        main_file = candidate
                        break
                if not main_file and js_files:
                    main_file = js_files[0]
                if main_file and shutil.which("node"):
                    cmd = ["node", main_file]
                elif main_file:
                    return "Error: Node.js not found. Install Node.js to run JavaScript code."

            elif language == "java":
                java_files = [f for f in files if f.endswith(".java")]
                if java_files and shutil.which("javac"):
                    # Compile all Java files
                    compile_cmd = ["javac"] + java_files
                    compile_result = subprocess.run(
                        compile_cmd,
                        capture_output=True, text=True,
                        cwd=self.base_path, timeout=self.execution_timeout
                    )
                    if compile_result.returncode != 0:
                        return f"Compilation Error:\n{compile_result.stderr}"

                    # Find the class with main method
                    main_class = None
                    for jf in java_files:
                        with open(os.path.join(self.base_path, jf), "r", encoding="utf-8") as f:
                            if "public static void main" in f.read():
                                main_class = jf.replace(".java", "")
                                break
                    if not main_class:
                        main_class = java_files[0].replace(".java", "")
                    cmd = ["java", main_class]
                elif java_files:
                    return "Error: javac not found. Install JDK to run Java code."

            elif language == "c" or language == "cpp":
                compiler = "gcc" if language == "c" else "g++"
                src_ext = ".c" if language == "c" else ".cpp"
                src_files = [f for f in files if f.endswith(src_ext)]
                if src_files and shutil.which(compiler):
                    out_name = "program.exe" if os.name == "nt" else "program"
                    out_path = os.path.join(self.base_path, out_name)
                    compile_cmd = [compiler, "-o", out_path] + [
                        os.path.join(self.base_path, f) for f in src_files
                    ]
                    compile_result = subprocess.run(
                        compile_cmd, capture_output=True, text=True,
                        timeout=self.execution_timeout
                    )
                    if compile_result.returncode != 0:
                        return f"Compilation Error:\n{compile_result.stderr}"
                    cmd = [out_path]
                elif src_files:
                    return f"Error: {compiler} not found. Install a C/C++ compiler."

            elif language == "go":
                go_files = [f for f in files if f.endswith(".go")]
                if go_files and shutil.which("go"):
                    cmd = ["go", "run", "."]
                elif go_files:
                    return "Error: Go not found. Install Go to run Go code."

            elif language == "ruby":
                rb_files = [f for f in files if f.endswith(".rb")]
                if rb_files and shutil.which("ruby"):
                    main_file = rb_files[0]
                    cmd = ["ruby", main_file]

            elif language == "shell":
                sh_files = [f for f in files if f.endswith(".sh") and f != "run.sh"]
                if sh_files:
                    cmd = ["bash", sh_files[0]] if shutil.which("bash") else ["sh", sh_files[0]]

            # Fallback: try run.sh with bash/sh
            if cmd is None and "run.sh" in files:
                if shutil.which("bash"):
                    cmd = ["bash", "run.sh"]
                elif shutil.which("sh"):
                    cmd = ["sh", "run.sh"]

            if cmd is None:
                return f"Error: Don't know how to run {language} code (no suitable runtime found)"

            # Execute
            result = subprocess.run(
                cmd,
                capture_output=True, text=True,
                cwd=self.base_path,
                timeout=self.execution_timeout
            )

            stdout = result.stdout.strip()
            stderr = result.stderr.strip()

            if result.returncode == 0:
                output = stdout if stdout else "(no output)"
                if stderr:
                    output += f"\n[stderr]: {stderr}"
                return f"Success: Execution finished (native).\nOutput:\n{output}"
            else:
                error_output = stderr if stderr else stdout
                return f"Error: Execution failed with exit code {result.returncode}.\nOutput:\n{error_output}"

        except subprocess.TimeoutExpired:
            return f"Error: Execution timed out after {self.execution_timeout}s"
        except Exception as e:
            return f"Error: Native execution failed: {str(e)}"

    # ============================
    # DOCKER EXECUTION
    # ============================
    def _run_in_container(self, command, detach=False):
        try:
            docker_cmd = [
                "docker", "run", "--rm",
                "-v", f"{self.base_path}:/app",
                "-p", "5000:5000",
                "ai-sandbox",
                "sh", "-c",
                command
            ]

            if detach:
                docker_cmd.insert(2, "-d")
                result = subprocess.run(docker_cmd, capture_output=True, text=True)
                if result.returncode == 0:
                    container_id = result.stdout.strip()
                    import time
                    time.sleep(2)

                    # Check if container is still running
                    inspect_res = subprocess.run(
                        ["docker", "inspect", "-f", "{{.State.Running}}", container_id],
                        capture_output=True, text=True
                    )

                    # Fetch logs
                    logs_res = subprocess.run(
                        ["docker", "logs", container_id],
                        capture_output=True, text=True
                    )
                    logs = (logs_res.stdout + "\n" + logs_res.stderr).strip()

                    if inspect_res.stdout.strip() == "true":
                        return f"Success: Container is running.\nLogs:\n{logs}"
                    else:
                        exit_res = subprocess.run(
                            ["docker", "inspect", "-f", "{{.State.ExitCode}}", container_id],
                            capture_output=True, text=True
                        )
                        exit_code = exit_res.stdout.strip()
                        if exit_code == "0":
                            return f"Success: Execution finished.\nLogs:\n{logs}"
                        else:
                            return f"Error: Execution failed with exit code {exit_code}.\nLogs:\n{logs}"
                return f"Error: Docker run failed: {result.stderr}"
            else:
                result = subprocess.run(
                    docker_cmd,
                    capture_output=True,
                    text=True,
                    timeout=self.execution_timeout
                )

                if result.returncode == 0:
                    return result.stdout
                return f"Error: {result.stderr}"

        except subprocess.TimeoutExpired:
            return "Error: Execution Timeout"
        except Exception as e:
            return f"Error: Docker Error: {str(e)}"
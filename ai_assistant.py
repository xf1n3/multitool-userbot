from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import requests

class LocalAIAssistant:

    def __init__(self, base_dir: str | os.PathLike[str]):
        self.base_dir = Path(base_dir).resolve()
        self.models_dir = self.base_dir / "models"
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.base_dir / "ai_config.json"
        self.history_path = self.base_dir / "ai_history.json"
        self.log_path = self.base_dir / "llama-server.log"
        self.process: subprocess.Popen | None = None
        self.log_handle = None
        self.chat_locks: dict[int, asyncio.Lock] = {}
        self.last_stats: dict[str, Any] | None = None
        self.config = self._load_config()
        self.history = self._load_history()

    def _default_config(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "server_command": "llama-server",
            "model": "",
            "host": "127.0.0.1",
            "port": 9931,
            "threads": 6,
            "parallel": 1,
            "batch_size": 1024,
            "ubatch_size": 512,
            "context_size": 16384,
            "flash_attention": "on",
            "cache_type_k": "q8_0",
            "cache_type_v": "q8_0",
            "reasoning_budget": 0,
            "spec_type": "none",
            "temperature": 0.7,
            "top_p": 0.9,
            "max_tokens": 1024,
            "history_messages": 16,
            "request_timeout": 300,
            "startup_timeout": 90,
            "system_prompt": "You are a helpful assistant. Answer clearly and accurately. Reply in the language used by the user.",
            "extra_args": [],
        }

    def _load_config(self) -> dict[str, Any]:
        defaults = self._default_config()
        if self.config_path.exists():
            try:
                stored = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    defaults.update(stored)
            except (OSError, json.JSONDecodeError):
                pass
        self.config = defaults
        self._save_config()
        return defaults

    def _save_config(self) -> None:
        temporary = self.config_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.config_path)

    def _load_history(self) -> dict[str, list[dict[str, str]]]:
        if not self.history_path.exists():
            return {}
        try:
            data = json.loads(self.history_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_history(self) -> None:
        temporary = self.history_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.history, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.history_path)

    @property
    def base_url(self) -> str:
        return f"http://{self.config['host']}:{int(self.config['port'])}/v1"

    def _model_path(self, model: str | None = None) -> Path | None:
        value = (model if model is not None else str(self.config.get("model", ""))).strip()
        if not value:
            return None
        path = Path(value).expanduser()
        if path.is_absolute():
            return path.resolve() if path.is_file() else None
        for candidate in (self.models_dir / path, self.base_dir / path):
            if candidate.is_file():
                return candidate.resolve()
        return None

    def _model_names(self) -> list[str]:
        found: dict[str, str] = {}
        for folder in (self.models_dir, self.base_dir):
            try:
                for path in folder.glob("*.gguf"):
                    found.setdefault(path.name, path.name)
            except OSError:
                continue
        return sorted(found.values(), key=str.casefold)

    def _server_args(self, model_path: Path) -> list[str]:
        values = {
            "{model}": str(model_path),
            "{port}": str(int(self.config["port"])),
            "{host}": str(self.config["host"]),
        }
        raw = self.config.get("extra_args", [])
        extra = [str(item) for item in raw] if isinstance(raw, list) else []
        args = [
            "-m", "{model}",
            "-t", str(int(self.config["threads"])),
            "-np", str(int(self.config["parallel"])),
            "-b", str(int(self.config["batch_size"])),
            "-ub", str(int(self.config["ubatch_size"])),
            "--reasoning-budget", str(int(self.config["reasoning_budget"])),
            "--port", "{port}",
            "--host", "{host}",
            "--jinja",
            "-c", str(int(self.config["context_size"])),
            "-fa", str(self.config["flash_attention"]),
            "-ctk", str(self.config["cache_type_k"]),
            "-ctv", str(self.config["cache_type_v"]),
        ]
        spec_type = str(self.config.get("spec_type", "")).strip()
        if spec_type:
            args.extend(["--spec-type", spec_type])
        args.extend(extra)
        return [values.get(arg, arg) for arg in args]

    def _server_is_ready_sync(self) -> bool:
        try:
            response = requests.get(f"{self.base_url}/models", timeout=1.5)
            return response.ok
        except requests.RequestException:
            return False

    async def _server_is_ready(self) -> bool:
        return await asyncio.to_thread(self._server_is_ready_sync)

    def _read_log_tail(self) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")[-1800:]
        except OSError:
            return ""

    async def start_server(self) -> str:
        if await self._server_is_ready():
            if self.process and self.process.poll() is None:
                return "Сервер уже запущен и управляется юзерботом."
            return "Сервер уже доступен, но запущен вне юзербота."

        model_path = self._model_path()
        if model_path is None:
            available = self._model_names()
            hint = "\nДоступные модели: " + ", ".join(available) if available else "\nПоложи файл .gguf в папку models/ рядом со скриптом."
            raise RuntimeError("Модель не найдена. Укажи её в ai_config.json или командой .ai model имя.gguf." + hint)

        command = [str(self.config.get("server_command", "llama-server"))] + self._server_args(model_path)
        self.log_handle = self.log_path.open("a", encoding="utf-8")
        creation_kwargs: dict[str, Any] = {
            "cwd": str(self.base_dir),
            "stdin": subprocess.DEVNULL,
            "stdout": self.log_handle,
            "stderr": subprocess.STDOUT,
        }
        if os.name == "nt":
            creation_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            creation_kwargs["start_new_session"] = True

        try:
            self.process = subprocess.Popen(command, **creation_kwargs)
        except FileNotFoundError as exc:
            self.log_handle.close()
            self.log_handle = None
            raise RuntimeError("Не найден llama-server. Проверь server_command в ai_config.json и PATH.") from exc
        except Exception:
            self.log_handle.close()
            self.log_handle = None
            raise

        deadline = time.monotonic() + int(self.config.get("startup_timeout", 90))
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                details = self._read_log_tail()
                await self.stop_server()
                raise RuntimeError("llama-server завершился при запуске. Последние строки лога:\n" + (details[-1200:] or "лог пуст"))
            if await self._server_is_ready():
                return f"Локальный сервер запущен. Модель: {model_path.name}"
            await asyncio.sleep(1)

        await self.stop_server()
        raise RuntimeError(f"llama-server не ответил за {self.config['startup_timeout']} сек. Проверь llama-server.log.")

    async def stop_server(self) -> str:
        process = self.process
        if process is None or process.poll() is not None:
            self.process = None
            if self.log_handle:
                self.log_handle.close()
                self.log_handle = None
            return "Управляемый llama-server уже остановлен."

        process.terminate()
        try:
            await asyncio.to_thread(process.wait, timeout=12)
        except subprocess.TimeoutExpired:
            process.kill()
            await asyncio.to_thread(process.wait)
        self.process = None
        if self.log_handle:
            self.log_handle.close()
            self.log_handle = None
        return "Локальный llama-server остановлен. Память модели освобождена."

    async def start_if_enabled(self) -> None:
        if self.config.get("enabled"):
            try:
                result = await self.start_server()
                print(f"Local AI: {result}")
            except Exception as exc:
                self.config["enabled"] = False
                self._save_config()
                print(f"Local AI is enabled but could not start: {exc}")

    async def shutdown(self) -> None:
        await self.stop_server()

    def _generate_sync(self, messages: list[dict[str, str]]) -> str:
        payload = {
            "model": "local-model",
            "messages": messages,
            "temperature": float(self.config["temperature"]),
            "top_p": float(self.config["top_p"]),
            "max_tokens": int(self.config["max_tokens"]),
            "stream": False,
        }
        started_at = time.monotonic()
        response = requests.post(
            f"{self.base_url}/chat/completions",
            json=payload,
            timeout=int(self.config["request_timeout"]),
        )
        response.raise_for_status()
        elapsed = time.monotonic() - started_at
        data = response.json()
        answer = data["choices"][0]["message"].get("content", "")
        if isinstance(answer, list):
            answer = "".join(part.get("text", "") for part in answer if isinstance(part, dict))
        answer = str(answer).strip()
        if not answer:
            raise RuntimeError("Модель вернула пустой ответ.")

        timings = data.get("timings") or {}
        usage = data.get("usage") or {}
        completion_tokens = timings.get("predicted_n", usage.get("completion_tokens"))
        prompt_tokens = timings.get("prompt_n", usage.get("prompt_tokens"))
        speed = timings.get("predicted_per_second")
        generation_time = timings.get("predicted_ms")

        if speed is None and generation_time and completion_tokens:
            speed = completion_tokens / (generation_time / 1000)

        self.last_stats = {
            "speed": float(speed) if speed is not None else None,
            "prompt_tokens": int(prompt_tokens) if prompt_tokens is not None else None,
            "completion_tokens": int(completion_tokens) if completion_tokens is not None else None,
            "generation_time": float(generation_time) / 1000 if generation_time is not None else None,
            "elapsed": elapsed,
        }
        return answer

    async def _answer(self, chat_id: int, prompt: str) -> str:
        lock = self.chat_locks.setdefault(chat_id, asyncio.Lock())
        async with lock:
            if not await self._server_is_ready():
                raise RuntimeError("llama-server недоступен. Запусти ассистента командой .ai on.")
            key = str(chat_id)
            history = self.history.setdefault(key, [])
            messages = [{"role": "system", "content": str(self.config["system_prompt"])}]
            messages.extend(history[-int(self.config["history_messages"]):])
            messages.append({"role": "user", "content": prompt})
            answer = await asyncio.to_thread(self._generate_sync, messages)
            history.extend([
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": answer},
            ])
            del history[:-int(self.config["history_messages"])]
            self._save_history()
            return answer

    async def _edit_result(self, event, answer: str) -> None:
        chunks = [answer[i:i + 3900] for i in range(0, len(answer), 3900)] or ["Пустой ответ."]
        await event.edit(chunks[0], link_preview=False)
        for chunk in chunks[1:]:
            await event.client.send_message(event.chat_id, chunk, link_preview=False)

    async def command(self, event, client, arg: str) -> None:
        value = arg.strip()
        sub, _, rest = value.partition(" ")
        sub = sub.lower()

        if sub in ("on", "start", "вкл", "включить"):
            self.config["enabled"] = True
            self._save_config()
            try:
                result = await self.start_server()
            except Exception as exc:
                await event.edit(f"Не удалось запустить локальный ИИ: {exc}")
                return
            await event.edit(result)
            return

        if sub in ("off", "stop", "выкл", "выключить"):
            self.config["enabled"] = False
            self._save_config()
            result = await self.stop_server()
            if await self._server_is_ready():
                result += "\nОбнаружен внешний сервер: он не принадлежит юзерботу и продолжает работать. Останови его в том терминале, где он был запущен."
            await event.edit(result)
            return

        if sub in ("status", "статус"):
            ready = await self._server_is_ready()
            process_state = "управляется юзерботом" if self.process and self.process.poll() is None else "внешний процесс" if ready else "не запущен"
            model = self.config.get("model") or "не выбрана"
            if self.last_stats is None:
                stats_text = "Статистика: запросов пока не было"
            else:
                stats = self.last_stats
                speed_text = f"{stats['speed']:.2f} токенов/сек" if stats["speed"] is not None else "недоступна в ответе API"
                prompt_text = str(stats["prompt_tokens"]) if stats["prompt_tokens"] is not None else "нет данных"
                completion_text = str(stats["completion_tokens"]) if stats["completion_tokens"] is not None else "нет данных"
                generation_text = f"{stats['generation_time']:.2f} сек" if stats["generation_time"] is not None else f"нет данных (весь запрос: {stats['elapsed']:.2f} сек)"
                stats_text = (
                    f"Скорость генерации: {speed_text}\n"
                    f"Входных токенов: {prompt_text}\n"
                    f"Сгенерировано токенов: {completion_text}\n"
                    f"Время генерации: {generation_text}"
                )
            text = (
                "Локальный AI assistant\n"
                f"Состояние: {'включён' if self.config.get('enabled') else 'выключен'}\n"
                f"Сервер: {'доступен' if ready else 'недоступен'} ({process_state})\n"
                f"Модель: {Path(model).name if model != 'не выбрана' else model}\n"
                f"{stats_text}\n"
                f"API: {self.base_url}"
            )
            await event.edit(text)
            return

        if sub in ("models", "модели"):
            models = self._model_names()
            if not models:
                await event.edit("GGUF-модели не найдены. Положи их в папку models/ рядом со скриптом.")
                return
            current = Path(str(self.config.get("model", ""))).name
            lines = ["Доступные модели:"]
            lines.extend(("• " + name + ("  [текущая]" if name == current else "")) for name in models)
            await event.edit("\n".join(lines))
            return

        if sub in ("model", "модель"):
            model = rest.strip()
            if not model:
                current = self.config.get("model") or "не выбрана"
                await event.edit(f"Текущая модель: {Path(current).name if current != 'не выбрана' else current}\nИспользование: .ai model имя.gguf")
                return
            path = self._model_path(model)
            if path is None:
                await event.edit("Модель не найдена. Посмотри список командой .ai models.")
                return
            was_managed = self.process is not None and self.process.poll() is None
            if was_managed:
                await self.stop_server()
            self.config["model"] = path.name
            self._save_config()
            if was_managed and self.config.get("enabled"):
                try:
                    result = await self.start_server()
                    await event.edit(f"Модель изменена. {result}")
                except Exception as exc:
                    await event.edit(f"Модель сохранена, но сервер не запустился: {exc}")
            elif await self._server_is_ready():
                await event.edit(f"Модель сохранена: {path.name}\nВнешний llama-server не перезапущен. Перезапусти его вручную, чтобы применить модель.")
            else:
                await event.edit(f"Модель сохранена: {path.name}\nЗапусти сервер командой .ai on.")
            return

        if sub in ("reset", "clear", "сброс"):
            self.history.pop(str(event.chat_id), None)
            self._save_history()
            await event.edit("История диалога в этом чате очищена.")
            return

        if not value:
            await event.edit(
                "Локальный AI assistant\n"
                ".ai текст — задать вопрос\n"
                ".ai on / .ai off — включить или выключить\n"
                ".ai status — состояние сервера\n"
                ".ai models — список моделей\n"
                ".ai model имя.gguf — сменить модель\n"
                ".ai reset — очистить историю"
            )
            return

        if not self.config.get("enabled"):
            await event.edit("Локальный ИИ выключен. Напиши .ai on, чтобы запустить сервер.")
            return

        await event.edit("Генерирую ответ…")
        try:
            answer = await self._answer(event.chat_id, value)
            await self._edit_result(event, answer)
        except requests.Timeout:
            await event.edit("Время ожидания ответа истекло. Попробуй более короткий запрос или увеличь request_timeout в ai_config.json.")
        except requests.RequestException as exc:
            await event.edit(f"Ошибка локального API: {type(exc).__name__}. Проверь llama-server.log.")
        except Exception as exc:
            await event.edit(f"Не удалось получить ответ: {str(exc)[:700]}")

import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
import threading   # run tasks in background so window doesn't freeze
import subprocess  # run system/terminal commands from Python
import requests    # send HTTP requests (to talk to Ollama)
import json        # read and parse JSON responses

# ─── CONFIG ─────────────────────────────────────────────────────
OLLAMA_URL = "http://localhost:11434/api/generate"  # Ollama runs as a local server on this address
DEFAULT_MODEL = "qwen3:4b"                          # the AI model to use (change to your pulled model)

# ─── WINDOWS TTS (PowerShell) ───────────────────────────────────
def speak(text: str):
    """Speak text using Windows built-in voice."""
    try:
        safe_text = text.replace('"', "'")  # swap double quotes to avoid breaking the PowerShell command

        # PowerShell script that uses Windows built-in speech engine (.NET)
        command = f'''
        Add-Type -AssemblyName System.Speech;
        $speak = New-Object System.Speech.Synthesis.SpeechSynthesizer;
        $speak.Speak("{safe_text}");
        '''
        subprocess.Popen(["powershell", "-Command", command])  # Popen = launch without waiting (non-blocking)
    except Exception as e:
        messagebox.showerror("TTS Error", str(e))  # show popup if something goes wrong


def stop_speech():
    """Stop speaking (kills PowerShell voice)."""
    subprocess.call("taskkill /f /im powershell.exe", shell=True)  # force kill all powershell processes


# ─── OLLAMA REQUEST ─────────────────────────────────────────────
def query_ollama(prompt, model, stream_callback, done_callback, error_callback):
    # 3 callbacks are passed in:
    #   stream_callback → called per token to update the text box live
    #   done_callback   → called when full response is ready (triggers speech)
    #   error_callback  → called if request fails (shows error popup)

    def run():
        try:
            response = requests.post(
                OLLAMA_URL,
                json={"model": model, "prompt": prompt, "stream": True},  # stream=True = send tokens one by one
                stream=True,
                timeout=120,  # give up after 2 minutes if no response
            )
            response.raise_for_status()  # crash early if Ollama returned an HTTP error

            full_text = []  # collect all tokens here to build the complete response

            # Ollama sends one JSON line per token, e.g: {"response": "Hello", "done": false}
            for line in response.iter_lines():
                if line:
                    data = json.loads(line)            # parse JSON line into a Python dict
                    token = data.get("response", "")  # extract just the text token
                    full_text.append(token)            # save token
                    stream_callback(token)             # send to GUI to display immediately

                    if data.get("done"):  # Ollama sets done=true on the last token
                        break

            done_callback("".join(full_text))  # join all tokens → full text → trigger speech

        except requests.exceptions.ConnectionError:
            error_callback("Ollama not running.\nRun: ollama serve")  # specific message for connection failure
        except Exception as e:
            error_callback(str(e))  # any other error

    threading.Thread(target=run, daemon=True).start()
    # run() is launched on a NEW background thread
    # daemon=True means thread auto-dies when the app closes


# ─── GUI APP ────────────────────────────────────────────────────
class App(tk.Tk):  # App inherits from tk.Tk meaning it IS the main window
    def __init__(self):
        super().__init__()               # initialize the Tkinter window
        self.title("Ollama TTS (Windows)")
        self.geometry("750x600")
        self.configure(bg="#1a1a2e")

        self._full_response = ""  # stores last response so Re-speak can replay it
        self._build_ui()          # build all the widgets

    def _build_ui(self):
        FG = "#ffffff"  # text color
        BG = "#1a1a2e"  # background color

        # Title label at the top
        tk.Label(self, text="OLLAMA TTS", bg=BG, fg="#e94560",
                 font=("Arial", 18, "bold")).pack(pady=10)

        # Horizontal frame for model label + input side by side
        frame = tk.Frame(self, bg=BG)
        frame.pack()

        tk.Label(frame, text="Model:", bg=BG, fg=FG).pack(side="left")

        self.model_var = tk.StringVar(value=DEFAULT_MODEL)  # StringVar auto-updates the Entry widget
        tk.Entry(frame, textvariable=self.model_var, width=15).pack(side="left", padx=5)

        # Prompt input area
        tk.Label(self, text="Enter Prompt:", bg=BG, fg=FG).pack(anchor="w", padx=10)

        self.prompt_box = scrolledtext.ScrolledText(self, height=4)  # multi-line input with scrollbar
        self.prompt_box.pack(fill="x", padx=10)

        # Buttons row
        btn_frame = tk.Frame(self, bg=BG)
        btn_frame.pack(pady=10)

        tk.Button(btn_frame, text="Generate & Speak", command=self._run).pack(side="left", padx=5)      # main action
        tk.Button(btn_frame, text="Stop",             command=stop_speech).pack(side="left", padx=5)    # stop audio
        tk.Button(btn_frame, text="Re-speak",         command=self._respeak).pack(side="left", padx=5)  # replay last response
        tk.Button(btn_frame, text="Clear",            command=self._clear).pack(side="left", padx=5)    # reset everything

        # Response display (read-only text box)
        tk.Label(self, text="Response:", bg=BG, fg=FG).pack(anchor="w", padx=10)

        self.response_box = scrolledtext.ScrolledText(self, state="disabled")  # disabled = user can't type here
        self.response_box.pack(fill="both", expand=True, padx=10, pady=5)      # fill all remaining space

        # Status bar at the bottom
        self.status_var = tk.StringVar(value="Ready")  # changing this variable auto-updates the label
        tk.Label(self, textvariable=self.status_var, bg=BG, fg="gray").pack(anchor="w", padx=10)

    # ─── FUNCTIONS ───────────────────────────────────────────────
    def _set_response(self, text, clear=True):
        self.response_box.configure(state="normal")  # temporarily enable so we can write to it

        if clear:
            self.response_box.delete("1.0", "end")  # wipe existing text ("1.0" = line 1, char 0)

        at_bottom = self.response_box.yview()[1] == 1.0  # check if user scrolled to the bottom

        self.response_box.insert("end", text)  # insert new text at the end

        if at_bottom:
            self.response_box.see("end")  # auto-scroll only if user was already at the bottom

        self.response_box.configure(state="disabled")  # lock it again so user can't edit

    def _append_token(self, token):
        self.after(0, lambda: self._set_response(token, clear=False))
        # self.after(0, ...) = safely schedule GUI update on the MAIN thread
        # You MUST do this when calling GUI code from a background thread

    def _on_done(self, text):
        self._full_response = text  # save full response for Re-speak button
        self.after(0, lambda: self.status_var.set("Done. Speaking..."))
        speak(text)  # trigger TTS

    def _on_error(self, msg):
        self.after(0, lambda: messagebox.showerror("Error", msg))  # show error popup
        self.after(0, lambda: self.status_var.set("Error"))

    def _run(self):
        prompt = self.prompt_box.get("1.0", "end").strip()  # read all text from prompt box

        if not prompt:
            messagebox.showwarning("Empty", "Enter something")  # don't allow empty prompt
            return

        self._set_response("", True)       # clear the response box
        self.status_var.set("Thinking...")  # update status bar

        query_ollama(
            prompt,
            self.model_var.get(),   # get current model name from the entry field
            self._append_token,     # callback: update text box per token
            self._on_done,          # callback: speak when fully done
            self._on_error          # callback: show error if failed
        )

    def _respeak(self):
        if self._full_response:
            speak(self._full_response)  # replay last response without re-querying Ollama

    def _clear(self):
        stop_speech()                      # stop any ongoing speech
        self.prompt_box.delete("1.0", "end")  # clear the prompt input
        self._set_response("", True)          # clear the response box
        self.status_var.set("Cleared")


# ─── RUN ───────────────────────────────────────────────────────
if __name__ == "__main__":
    app = App()       # create the window
    app.mainloop()    # start the Tkinter event loop (keeps window open + listens for clicks)
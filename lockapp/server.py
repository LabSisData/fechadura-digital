"""Interface web exclusivamente local; não expor na rede sem projeto de segurança."""
from collections import deque
from datetime import timedelta
import secrets
import os
import time
import threading
from functools import wraps

from flask import (Flask, Response, abort, flash, jsonify, redirect,
                   render_template, request, session, url_for)

from .diagnostics import SystemMetrics
from .core import diagnostic_port_valid
from scripts.diagnostico_serial import check
from .serial_bench import SERIAL_TEST_LOCK

ATTEMPTS = deque()
ATTEMPTS_LOCK = threading.Lock()

AUDIT_LABELS = {
    "access_granted": "Comando de liberação registrado",
    "access_actuation_failed": "Falha no acionamento físico: liberação não confirmada",
    "access_simulated": "Liberação simulada",
    "serial_simulation_ok": "Diagnóstico serial após simulação: OK",
    "serial_simulation_failed": "Diagnóstico serial após simulação: falha",
    "face_bench_ok": "Demonstração de bancada (registro histórico)",
    "face_bench_failed": "Falha na demonstração facial de bancada",
    "admin_login": "Login administrativo",
    "login_failed": "Falha no login administrativo",
    "password_changed": "Senha administrativa alterada",
    "camera_changed": "Configuração da câmera alterada",
    "access_settings_changed": "Configuração de acesso alterada",
    "operation_mode_changed": "Modo de operação alterado",
    "enrolled": "Pessoa cadastrada",
    "permission_changed": "Permissão alterada",
    "deleted": "Cadastro excluído",
}


def create_app(store, vision):
    app = Flask(__name__)
    system_metrics = SystemMetrics()
    app.secret_key = store.session_key
    app.config.update(
        MAX_CONTENT_LENGTH=8192, SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_SECURE=False,
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=15),
        SESSION_REFRESH_EACH_REQUEST=False,
    )

    @app.before_request
    def csrf_check():
        # Loopback binding plus Host validation prevents browser DNS rebinding.
        host = request.host
        if not (host in ("localhost", "127.0.0.1", "[::1]") or
                any(host.startswith(prefix + ":") and host[len(prefix)+1:].isdigit()
                    for prefix in ("localhost", "127.0.0.1", "[::1]"))):
            abort(400)
        if request.method != "POST":
            return
        sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token")
        expected = session.get("csrf")
        if not expected or not sent or not secrets.compare_digest(expected, sent):
            abort(403)

    @app.after_request
    def hardened_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; "
            "script-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'")
        return response

    @app.context_processor
    def inject():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return {"csrf_token": session["csrf"]}

    def admin_only(view):
        @wraps(view)
        def inner(*args, **kwargs):
            if not session.get("admin"):
                return redirect(url_for("login"))
            if session.get("auth_version") != store.session_version():
                session.clear()
                return redirect(url_for("login"))
            return view(*args, **kwargs)
        return inner

    @app.get("/")
    def home():
        return render_template("index.html", page="home")

    @app.get("/video")
    def video():
        def frames():
            previous = None
            while not vision.stop.is_set():
                current = vision.frame()
                if current and current is not previous:
                    previous = current
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                           + current + b"\r\n")
                time.sleep(0.05)
        return Response(frames(),
                        mimetype="multipart/x-mixed-replace; boundary=frame")

    @app.get("/api/status")
    def status():
        state = vision.snapshot()
        if not session.get("admin") or session.get("auth_version") != store.session_version():
            # Kiosk does not disclose identities or enrollment details.
            for prefix in ("Identidade autorizada (simulação): ", "Acesso permitido: ", "Cadastro concluído: "):
                if state.get("status", "").startswith(prefix):
                    state["status"] = prefix.rstrip(": ")
                    break
            for key in ("enrollment", "enrollment_result", "enrollment_state",
                        "enrollment_total", "enrollment_seconds"):
                state.pop(key, None)
        return jsonify(state)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            now = time.monotonic()
            with ATTEMPTS_LOCK:
                while ATTEMPTS and ATTEMPTS[0] < now - 300:
                    ATTEMPTS.popleft()
                if len(ATTEMPTS) >= 5:
                    flash("Muitas tentativas. Tente novamente em alguns minutos.")
                else:
                    # Serialize password verification with password changes.
                    with store.lock:
                        if store.verify_password(request.form.get("password", "")):
                            ATTEMPTS.clear()
                            session.clear()
                            session["admin"] = True
                            session["auth_version"] = store.session_version()
                            session["csrf"] = secrets.token_urlsafe(32)
                            session.permanent = True
                            store.audit("admin_login")
                            return redirect(url_for("settings"))
                    ATTEMPTS.append(now)
                    store.audit("login_failed")
                    flash("Senha incorreta")
        return render_template("index.html", page="login")

    @app.post("/logout")
    @admin_only
    def logout():
        vision.cancel_enroll()
        session.clear()
        return redirect(url_for("home"))

    @app.get("/settings")
    @admin_only
    def settings():
        event = request.args.get("event", "")
        if event not in AUDIT_LABELS:
            event = ""
        hours = request.args.get("hours", 168, type=int)
        if hours not in (24, 72, 168):
            hours = 168
        page = request.args.get("audit_page", 1, type=int)
        history = store.audit_page(event or None, hours, page)
        return render_template("index.html", page="settings",
                               config=store.settings(),
                               people=store.list_people(),
                               history=history, audit_labels=AUDIT_LABELS,
                               audit_event=event, audit_hours=hours,
                               snapshot=vision.snapshot(),
                               serial_port=os.getenv("LOCK_SERIAL_DIAGNOSTIC_PORT", ""),
                               serial_ready=diagnostic_port_valid(os.getenv("LOCK_SERIAL_DIAGNOSTIC_PORT", "")))

    @app.post("/operation-mode")
    @admin_only
    def operation_mode():
        if vision.snapshot()["relay_mode"] not in ("mock", "arduino"):
            abort(403)
        mode = request.form.get("mode", "")
        if mode not in ("mock", "arduino"):
            abort(400)
        try:
            vision.set_operation_mode(mode, isolated=request.form.get("isolated") == "1")
            flash("Modo de operação salvo.")
        except ValueError as exc:
            flash(str(exc))
        return redirect(url_for("settings", _anchor="funcionamento"))

    @app.post("/serial-diagnostic")
    @admin_only
    def serial_diagnostic():
        if vision.snapshot()["relay_mode"] not in ("mock", "arduino"):
            abort(403)
        port = os.getenv("LOCK_SERIAL_DIAGNOSTIC_PORT", "")
        if not port.startswith(("/dev/ttyUSB", "/dev/ttyACM", "/dev/serial/by-id/")):
            flash("Configure LOCK_SERIAL_DIAGNOSTIC_PORT antes do teste.")
        elif request.form.get("isolated") != "1":
            flash("Confirme a bancada isolada, sem atuador conectado.")
        elif not SERIAL_TEST_LOCK.acquire(blocking=False):
            flash("Já existe um diagnóstico serial em andamento.")
        else:
            try:
                import serial
                ok = check(port, serial.Serial)
                flash("Arduino: comunicação confirmada (OK)." if ok else
                      "Arduino: resposta ausente ou inesperada.")
            except ImportError:
                flash("Dependência pyserial indisponível.")
            except OSError:
                flash("Arduino: comunicação indisponível. Confira a conexão e as permissões.")
            finally:
                SERIAL_TEST_LOCK.release()
        return redirect(url_for("settings", _anchor="funcionamento"))

    @app.get("/api/diagnostics")
    @admin_only
    def diagnostics():
        health = getattr(vision.relay, "health", lambda: {"arduino_state": "not_configured"})
        preview = getattr(vision, "preview_metrics", lambda: {"preview_fps": None})
        return jsonify({**system_metrics.snapshot(), **vision.metrics.snapshot(), **preview(), **health()})

    @app.post("/change-password")
    @admin_only
    def change_password():
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        if not store.verify_password(current):
            flash("Senha atual incorreta.")
        elif new != confirm:
            flash("A confirmação não corresponde à nova senha.")
        else:
            try:
                store.set_password(new)
                session.clear()
                flash("Senha alterada. Faça login novamente.")
                return redirect(url_for("login"))
            except ValueError as exc:
                flash(str(exc))
        return redirect(url_for("settings"))

    @app.post("/camera")
    @admin_only
    def camera():
        try:
            store.set_camera({
                "device": request.form["device"],
                "width": request.form["width"],
                "height": request.form["height"],
                "fps": request.form["fps"],
                "flip": "flip" in request.form,
            })
            vision.restart.set()
            flash("Configuração salva. Reiniciando câmera.")
            store.audit("camera_changed")
        except (ValueError, KeyError) as exc:
            flash("Configuração inválida: " + str(exc))
        return redirect(url_for("settings"))

    @app.post("/access")
    @admin_only
    def access():
        try:
            store.set_access({
                "min_score": request.form["min_score"],
                "confirm_frames": request.form["confirm_frames"],
                "pulse_seconds": request.form["pulse_seconds"],
                "cooldown_seconds": request.form["cooldown_seconds"],
            })
            store.audit("access_settings_changed")
            flash("Parâmetros de reconhecimento salvos.")
        except (ValueError, KeyError) as exc:
            flash("Configuração inválida: " + str(exc))
        return redirect(url_for("settings"))

    @app.post("/restart-camera")
    @admin_only
    def restart_camera():
        vision.restart.set()
        flash("Reinício de câmera solicitado.")
        return redirect(url_for("settings"))

    @app.post("/enroll")
    @admin_only
    def enroll():
        try:
            if request.form.get("consent") != "1":
                raise ValueError("Confirme o consentimento antes de cadastrar.")
            vision.begin_enroll(request.form.get("name", ""))
            flash("Cadastro iniciado. Siga as orientações na tela.")
        except ValueError as exc:
            flash(str(exc))
        return redirect(url_for("settings", _anchor="cadastro"))

    @app.post("/enroll/cancel")
    @admin_only
    def cancel_enroll():
        vision.cancel_enroll()
        return redirect(url_for("settings", _anchor="cadastro"))

    @app.post("/person/<person_id>/permission")
    @admin_only
    def permission(person_id):
        try:
            store.set_enabled(person_id, request.form.get("enabled") == "1")
            vision.refresh()
            flash("Permissão atualizada.")
        except ValueError as exc:
            flash(str(exc))
        return redirect(url_for("settings"))

    @app.post("/person/<person_id>/delete")
    @admin_only
    def delete(person_id):
        try:
            store.delete_person(person_id)
            vision.refresh()
            flash("Cadastro e biometria excluídos.")
        except ValueError as exc:
            flash(str(exc))
        return redirect(url_for("settings"))

    return app

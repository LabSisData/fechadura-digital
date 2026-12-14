"""Interface web exclusivamente local; não expor na rede sem projeto de segurança."""
from collections import deque
from datetime import timedelta
import secrets
import time
from functools import wraps

from flask import (Flask, Response, abort, flash, jsonify, redirect,
                   render_template, request, session, url_for)

from .diagnostics import SystemMetrics
from .serial_diagnostics import test_arduino_connection, test_bench_relay

ATTEMPTS = deque()

AUDIT_LABELS = {
    "access_granted": "Comando de liberação registrado",
    "access_simulated": "Liberação simulada",
    "face_bench_ok": "Demonstração facial de bancada confirmada pelo Arduino",
    "face_bench_failed": "Falha na demonstração facial de bancada",
    "admin_login": "Login administrativo",
    "login_failed": "Falha no login administrativo",
    "password_changed": "Senha administrativa alterada",
    "camera_changed": "Configuração da câmera alterada",
    "access_settings_changed": "Configuração de acesso alterada",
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
            return view(*args, **kwargs)
        return inner

    @app.get("/")
    def home():
        return render_template("index.html", page="home")

    @app.get("/video")
    def video():
        def frames():
            while not vision.stop.is_set():
                current = vision.frame()
                if current:
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                           + current + b"\r\n")
                time.sleep(0.13)
        return Response(frames(),
                        mimetype="multipart/x-mixed-replace; boundary=frame")

    @app.get("/api/status")
    def status():
        state = vision.snapshot()
        if not session.get("admin"):
            for key in ("enrollment", "enrollment_result", "enrollment_state",
                        "enrollment_total", "enrollment_seconds"):
                state.pop(key, None)
        return jsonify(state)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            now = time.monotonic()
            while ATTEMPTS and ATTEMPTS[0] < now - 300:
                ATTEMPTS.popleft()
            if len(ATTEMPTS) >= 5:
                flash("Muitas tentativas. Tente novamente em alguns minutos.")
            elif store.verify_password(request.form.get("password", "")):
                ATTEMPTS.clear()
                session.clear()
                session["admin"] = True
                session["csrf"] = secrets.token_urlsafe(32)
                session.permanent = True
                store.audit("admin_login")
                return redirect(url_for("settings"))
            else:
                ATTEMPTS.append(now)
                store.audit("login_failed")
                flash("Senha incorreta")
        return render_template("index.html", page="login")

    @app.post("/logout")
    @admin_only
    def logout():
        vision.cancel_face_bench()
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
                               snapshot=vision.snapshot())

    @app.get("/api/diagnostics")
    @admin_only
    def diagnostics():
        return jsonify({**system_metrics.snapshot(), **vision.metrics.snapshot()})

    @app.post("/diagnostics/arduino")
    @admin_only
    def arduino_diagnostics():
        if vision.relay.mode != "mock":
            flash("Diagnóstico disponível somente em simulação.")
        elif request.form.get("disconnected") != "1":
            flash("Confirme que o relé e quaisquer cargas estão desconectados do Arduino.")
        else:
            _, message = test_arduino_connection()
            flash(message)
        return redirect(url_for("settings"))

    @app.post("/diagnostics/relay-bench")
    @admin_only
    def relay_bench_diagnostics():
        if vision.relay.mode != "mock":
            flash("Teste de bancada disponível somente em simulação.")
        elif request.form.get("isolated") != "1":
            flash("Confirme a bancada isolada, sem cargas nos contatos do relé.")
        else:
            _, message = test_bench_relay()
            flash(message)
        return redirect(url_for("settings"))

    @app.post("/diagnostics/face-bench")
    @admin_only
    def face_bench():
        if request.form.get("isolated") != "1":
            flash("Confirme a bancada isolada e supervisionada.")
        else:
            try:
                vision.arm_face_bench()
                return redirect(url_for("home"))
            except ValueError as exc:
                flash(str(exc))
        return redirect(url_for("settings", _anchor="funcionamento"))

    @app.post("/diagnostics/face-bench/cancel")
    @admin_only
    def cancel_face_bench():
        vision.cancel_face_bench()
        return redirect(url_for("settings", _anchor="funcionamento"))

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
                vision.cancel_face_bench()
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
        vision.cancel_face_bench()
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

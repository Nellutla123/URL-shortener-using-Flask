from flask import Flask, request, redirect, render_template, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.exc import IntegrityError
from datetime import datetime
import string, random
from urllib.parse import urlparse

app = Flask(__name__)
app.secret_key = "nellutla"  

# --- SQLite Config ---
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///urls.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

# --- Model ---
class URL(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    short_code = db.Column(db.String(16), unique=True, nullable=False, index=True)
    original_url = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    visit_count = db.Column(db.Integer, default=0, nullable=False)

    def __repr__(self):
        return f"<URL {self.short_code} -> {self.original_url[:30]}...>"

# --- Helpers ---
ALPHABET = string.ascii_letters + string.digits

def generate_short_code(length=6):
    return ''.join(random.choices(ALPHABET, k=length))

def ensure_scheme(u: str) -> str:
    if not u.lower().startswith(("http://", "https://")):
        return "http://" + u
    return u

def is_valid_url(u: str) -> bool:
    try:
        parsed = urlparse(u)
        return all([parsed.scheme in ("http", "https"), parsed.netloc])
    except Exception:
        return False

# --- Routes ---
with app.app_context():
    db.create_all()  

@app.route("/", methods=["GET", "POST"])
def home():
    short_url = None
    error_field = None
    if request.method == "POST":
        original_url = (request.form.get("original_url") or "").strip()
        custom_code = (request.form.get("custom_code") or "").strip()

        if not original_url:
            flash("Please enter a URL.", "danger")
            error_field = "original_url"
        else:
            original_url = ensure_scheme(original_url)
            if not is_valid_url(original_url):
                flash("Please enter a valid URL (with a valid domain).", "danger")
                error_field = "original_url"

        if error_field is None:
            # choose code: custom or random unique
            short_code = custom_code or generate_short_code()
            # If custom provided, validate charset/length
            if custom_code:
                allowed = set(ALPHABET)
                if not (1 <= len(custom_code) <= 16 and set(custom_code) <= allowed):
                    flash("Custom code must be 1–16 chars, letters and digits only.", "danger")
                    error_field = "custom_code"
            if error_field is None:
                # Try to persist (retry a few times for random collisions)
                for _ in range(5):
                    try:
                        url = URL(short_code=short_code, original_url=original_url)
                        db.session.add(url)
                        db.session.commit()
                        short_url = request.host_url + short_code
                        flash("Short URL created!", "success")
                        break
                    except IntegrityError:
                        db.session.rollback()
                        if custom_code:
                            flash("That custom code is already taken.", "danger")
                            error_field = "custom_code"
                            break
                        short_code = generate_short_code()  # retry with new random code
                else:
                    flash("Couldn't generate a unique code. Please try again.", "danger")

    # Show recent links (latest 10)
    recent = URL.query.order_by(URL.created_at.desc()).limit(10).all()
    return render_template("index.html", short_url=short_url, recent=recent)

@app.route("/<short_code>")
def redirect_url(short_code):
    url = URL.query.filter_by(short_code=short_code).first()
    if url:
        url.visit_count += 1
        db.session.commit()
        return redirect(url.original_url)
    flash("Invalid or expired link.", "danger")
    return redirect(url_for("home"))

# Optional: tiny JSON API to shorten via POST
@app.route("/api/shorten", methods=["POST"])
def api_shorten():
    data = request.get_json(silent=True) or {}
    original_url = ensure_scheme(str(data.get("url", "")).strip())
    custom_code = (data.get("code") or "").strip()
    if not is_valid_url(original_url):
        return {"ok": False, "error": "invalid_url"}, 400

    short_code = custom_code or generate_short_code()
    if custom_code and (not (1 <= len(custom_code) <= 16) or any(ch not in ALPHABET for ch in custom_code)):
        return {"ok": False, "error": "invalid_code"}, 400

    for _ in range(5):
        try:
            url = URL(short_code=short_code, original_url=original_url)
            db.session.add(url)
            db.session.commit()
            return {"ok": True, "short": request.host_url + short_code}
        except IntegrityError:
            db.session.rollback()
            if custom_code:
                return {"ok": False, "error": "code_taken"}, 409
            short_code = generate_short_code()

    return {"ok": False, "error": "exhausted"}, 500

if __name__ == "__main__":
    # Change port if you like: app.run(debug=True, port=8000)
    app.run(debug=True, port=5000)
    
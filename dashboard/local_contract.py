"""Client-side contract preparation. No submitted data, no legal signature, no ledger writes."""
from flask import abort, request, send_file

FILES = {
    "local-wizard.css": ("local-wizard.css", "text/css"),
    "local-pdf.js": ("local-pdf.js", "application/javascript"),
    "local-photoact.js": ("local-photoact.js", "application/javascript"),
    "local-sign-owner.js": ("local-sign-owner.js", "application/javascript"),
    "local-contract.js": ("local-contract.js", "application/javascript"),
    "contract-template.txt": ("local-contract-template.txt", "text/plain"),
    "tesseract.min.js": ("local-contract-ocr/tesseract.min.js", "application/javascript"),
    "worker.min.js": ("local-contract-ocr/worker.min.js", "application/javascript"),
    "tesseract-core-lstm.wasm.js": ("local-contract-ocr/tesseract-core-lstm.wasm.js", "application/javascript"),
    "eng.traineddata.gz": ("local-contract-ocr/eng.traineddata.gz", "application/octet-stream"),
    "rus.traineddata.gz": ("local-contract-ocr/rus.traineddata.gz", "application/octet-stream"),
}
PREFIX = "/contract-local"
CSP = ("default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; "
       "worker-src 'self'; connect-src 'self'; img-src 'self' data: blob:; "
       "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'none'; object-src 'none'")

def register(app, static_dir):
    def no_params():
        if request.query_string:
            abort(400)

    @app.get(PREFIX)
    def local_contract_page():
        no_params()
        return send_file(static_dir / "local-contract.html", mimetype="text/html", max_age=0)

    @app.get(PREFIX + "/photoact")
    def local_photoact_page():
        no_params()
        return send_file(static_dir / "local-photoact.html", mimetype="text/html", max_age=0)

    @app.get(PREFIX + "/assets/<asset>")
    def local_contract_asset(asset):
        no_params()
        if asset not in FILES:
            abort(404)
        path, mime = FILES[asset]
        return send_file(static_dir / path, mimetype=mime, max_age=0)

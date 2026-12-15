import os
from flask import Flask, jsonify

app = Flask(__name__)
VERSION = os.getenv("APP_VERSION", "v1")

@app.route("/")
def home():
    return jsonify(message="Hello from the GitOps platform, deployed bu CI", version=VERSION)

@app.route("/health")
def health():
    return jsonify(status="ok"), 200
#!/usr/bin/env bash
# Enterprise 360 — frontend build: compiles TypeScript React sources into the single
# static/app.js bundle that index.html loads. Run this after editing static/app.tsx
# or static/charts.tsx, then redeploy the app.
#
# Prereq: esbuild binary on PATH (https://esbuild.github.io) — e.g. download the
# linux-arm64 or linux-x64 tarball from https://registry.npmjs.org/@esbuild/ and run package/bin/esbuild
set -euo pipefail
cd "$(dirname "$0")"

esbuild static/app.tsx --bundle --minify --format=iife --jsx=transform \
  '--define:process.env.NODE_ENV="production"' \
  --outfile=static/app.js

echo "built static/app.js ($(wc -c < static/app.js) bytes)"

# cache-bust: stamp a fresh version into index.html so browsers pick up the new bundle
STAMP=$(date +%Y%m%d%H%M)
sed -i "s|/static/app.js?v=[0-9]*|/static/app.js?v=${STAMP}|; s|/static/styles.css?v=[0-9]*|/static/styles.css?v=${STAMP}|" static/index.html
echo "stamped index.html with v=${STAMP}"
echo "vendor files (static/vendor/*.js) are stock React 18.3.1 UMD builds — only replace together."

"""Evaluación manual del importador de informes contra Groq real.

Corre ``structure_report`` sobre textos reales y muestra tokens consumidos,
tiempo, advertencias, fidelidad y, si hay respuesta esperada, las diferencias.

Las muestras tienen datos de clientes: deben quedar FUERA del repo (el script
se niega a leer una carpeta dentro de él). No toca la base de datos ni el perfil.

Uso:
    GROQ_API_KEY=gsk_... uv run python scripts/eval_report_import.py ~/muestras-informes
    ... --model openai/gpt-oss-120b --pause 20 --out ~/muestras-informes/resultados

Carpeta de muestras:
    informe-a.md                 texto libre (también .txt)
    informe-a.esperado.json      opcional: respuesta ideal (mismo esquema que la IA)

Por cada muestra se escribe ``<out>/<nombre>.resultado.json`` (por defecto
``<muestras>/resultados/``) con la salida cruda, la normalizada y las métricas.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = "llama-3.3-70b-versatile"


def _outline(rep) -> list[str]:
    """Informe como texto plano numerado, para comparar con difflib."""
    lines = []
    for label, value in [*rep.client.items(), ("issue_date", rep.issue_date),
                         *(("service." + k, v) for k, v in rep.service.items())]:
        lines.append(f"{label}: {value}")
    for i, sec in enumerate(rep.sections, 1):
        lines.append(f"{i}. {sec['title']}")
        lines += [f"    - {item}" for item in sec["items"]]
        for j, sub in enumerate(sec["subsections"], 1):
            lines.append(f"  {i}.{j}. {sub['title']}")
            lines += [f"      - {item}" for item in sub["items"]]
    lines.append(f"observaciones: {rep.observations}")
    return lines


def _samples(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir()
                  if p.suffix in (".md", ".txt") and p.is_file())


def _run_one(path: Path, args, key: str):
    from docpro_frontend.services.groq_service import StructureError, structure_report

    text = path.read_text(encoding="utf-8")
    for attempt in range(2):
        start = time.monotonic()
        try:
            result = structure_report(text, key, args.model)
            return text, result, time.monotonic() - start, None
        except StructureError as exc:
            wait = exc.retry_after
            if exc.kind == "rate_limit" and attempt == 0 and wait and wait <= args.max_wait:
                print(f"  429: espero {wait} s y reintento…", flush=True)
                time.sleep(wait + 1)
                continue
            return text, None, time.monotonic() - start, exc
    raise AssertionError("inalcanzable")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("samples", type=Path, help="carpeta con las muestras (fuera del repo)")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--out", type=Path, help="carpeta de resultados (por defecto <muestras>/resultados)")
    parser.add_argument("--pause", type=float, default=0, help="segundos entre muestras")
    parser.add_argument("--max-wait", type=int, default=120,
                        help="espera máxima ante un 429 antes de abandonar la muestra")
    args = parser.parse_args()

    from docpro_backend.services import report_import

    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        print("Falta GROQ_API_KEY en el entorno.", file=sys.stderr)
        return 2
    folder = args.samples.expanduser().resolve()
    if not folder.is_dir():
        print(f"No existe la carpeta {folder}", file=sys.stderr)
        return 2
    if folder.is_relative_to(REPO):
        print("Las muestras tienen datos de clientes: ponlas fuera del repo.", file=sys.stderr)
        return 2
    out = (args.out.expanduser().resolve() if args.out else folder / "resultados")
    if out.is_relative_to(REPO):
        print("La carpeta de resultados debe quedar fuera del repo.", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)

    samples = _samples(folder)
    if not samples:
        print(f"Sin archivos .md o .txt en {folder}", file=sys.stderr)
        return 2

    rows, rate_limit = [], {}
    for n, path in enumerate(samples):
        if n and args.pause:
            time.sleep(args.pause)
        print(f"\n━━ {path.name}", flush=True)
        text, result, seconds, error = _run_one(path, args, key)
        record = {"archivo": path.name, "caracteres": len(text), "segundos": round(seconds, 1)}
        if error is not None:
            print(f"  ERROR ({error.kind}): {error.message}")
            record["error"] = {"kind": error.kind, "message": error.message}
            rows.append(record)
            (out / f"{path.stem}.resultado.json").write_text(
                json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
            continue

        rep = result.report
        rate_limit = result.rate_limit or rate_limit
        record.update({
            "modelo": result.model, "llamadas": result.calls,
            "tokens_prompt": result.prompt_tokens, "tokens_respuesta": result.completion_tokens,
            "tokens_total": result.total_tokens,
            "secciones": len(rep.sections),
            "cobertura": round(rep.fidelity.coverage, 3),
            "advertencias": rep.all_warnings(),
            "palabras_faltantes": rep.fidelity.missing_words,
        })
        print(f"  {result.model} · {result.calls} llamada(s) · {seconds:.1f} s · "
              f"tokens {result.prompt_tokens} + {result.completion_tokens} = {result.total_tokens}")
        print(f"  {len(rep.sections)} secciones · cobertura {rep.fidelity.coverage:.1%}")
        for w in rep.all_warnings():
            print(f"  ⚠ {w}")
        if rep.fidelity.missing_words:
            print("  palabras faltantes:", ", ".join(rep.fidelity.missing_words[:30]))

        expected_path = path.with_name(f"{path.stem}.esperado.json")
        if expected_path.exists():
            expected = report_import.normalize(json.loads(expected_path.read_text(encoding="utf-8")))
            diff = list(difflib.unified_diff(_outline(expected), _outline(rep),
                                             "esperado", "resultado", lineterm="", n=1))
            record["diferencias"] = diff
            print("  = igual al esperado" if not diff else f"  ≠ {len(diff)} líneas de diferencia:")
            for line in diff[:80]:
                print("    " + line)

        payload = {**record, "crudo": result.raw, "normalizado": asdict(rep)}
        (out / f"{path.stem}.resultado.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        rows.append(record)

    ok = [r for r in rows if "error" not in r]
    print("\n━━ Resumen")
    print(f"  {len(ok)}/{len(rows)} muestras sin error · resultados en {out}")
    if ok:
        totals = [r["tokens_total"] for r in ok]
        print(f"  tokens por informe: mín {min(totals)} · prom {sum(totals) // len(totals)} · máx {max(totals)}")
        print(f"  caracteres por informe: máx {max(r['caracteres'] for r in ok)}")
    if rate_limit:
        print("  cabeceras de límite de Groq (último informe):")
        for k, v in sorted(rate_limit.items()):
            print(f"    {k}: {v}")
        tpm = rate_limit.get("x-ratelimit-limit-tokens")
        if ok and tpm and tpm.isdigit():
            print(f"  ≈ {int(tpm) // max(totals)} informes por minuto en el peor caso "
                  f"(límite {tpm} tokens/min)")
    return 0 if len(ok) == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())

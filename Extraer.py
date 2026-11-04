#!/usr/bin/env python3
"""
Extrae recetas de recetarios en PDF (digitales) y las convierte en tablas.

Pipeline:
  1. pdfplumber lee cada página conservando la posición de las columnas
     (layout=True), para que las tablas por nivel escolar sigan alineadas.
  2. Se segmenta el libro usando la palabra "Ingredientes" como ancla.
  3. Cada segmento se manda a Gemini, que devuelve JSON con TODAS las cantidades
     por nivel (preescolar, primaria, secundaria, adulto, sin_nivel).
  4. La regla de porción se aplica aquí en Python (no en el LLM):
        - se usa "primaria"
        - si la receta solo trae una cantidad sin nivel -> se asume primaria
        - si no se indica el número de porciones -> se asume 1
  5. Salidas: JSONL (receta completa + texto crudo) y CSV (un renglón por ingrediente),
     más un CSV de casos que conviene revisar a mano.

Uso:
    PowerShell:
        $env:GEMINI_API_KEY="..."
        pip install pdfplumber google-genai pydantic
        python Extraer.py ./recetarios --salida ./salida --libros 3
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal, Optional

import pdfplumber
from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

# ----------------------------------------------------------------------------
# Configuración
# ----------------------------------------------------------------------------
MODELO = os.getenv("MODELO_EXTRACCION", "gemini-2.5-flash")
VERSION_ESQUEMA = "v2"          # cámbiala si modificas el prompt o el esquema (invalida el caché)
LINEAS_PREVIAS = 4              # líneas antes de "Ingredientes" que se incluyen (aquí suele estar el título)
MAX_CARACTERES_CHUNK = 15000    # tope de texto por receta enviado al modelo
ANCLA = re.compile(r"^\s*ingredientes\b", re.IGNORECASE)

NIVEL_BASE = "primaria"
Nivel = Literal["preescolar", "primaria", "secundaria", "adulto", "sin_nivel"]

# Factor para escalar de primaria a adulto. Defínelo con una referencia
# nutrimental justificable (p. ej. razón de requerimientos energéticos).
# Si es None, no se genera la columna escalada.
FACTOR_ADULTO_SOBRE_PRIMARIA: Optional[float] = None

# ----------------------------------------------------------------------------
# Esquema y prompt
# ----------------------------------------------------------------------------
SISTEMA = """Eres un extractor de datos de recetarios mexicanos. Recibes el texto de UNA receta \
extraído de un PDF (las tablas conservan la posición de sus columnas con espacios).

Reglas:
- Extrae solo lo que aparece en el texto. No inventes ingredientes, cantidades ni porciones.
- Las primeras líneas pueden contener el título de la receta. Las últimas líneas pueden pertenecer \
al título de la SIGUIENTE receta: ignóralas.
- Si el texto no es una receta (introducción, índice, tablas nutrimentales sueltas), devuelve es_receta=false.
- Muchas recetas traen cantidades por nivel: preescolar, primaria, secundaria, adulto. Si hay \
columnas, alinea cada cantidad con el encabezado de su columna. Devuelve una entrada en \
"cantidades" por cada nivel presente. Ignora "adulto mayor" u otros niveles distintos.
- Si el ingrediente trae una sola cantidad sin indicar nivel, usa nivel "sin_nivel".
- Convierte fracciones a decimales (1/2 -> 0.5, 1 1/2 -> 1.5). Si la cantidad no es numérica \
("al gusto", "una pizca", "c/n"), pon cantidad=null y conserva el texto en texto_original.
- unidad: tal como aparece, en minúsculas (g, kg, ml, l, taza, cucharada, cucharadita, pieza...). \
Si no hay unidad (p. ej. "2 jitomates"), usa "pieza".
- porciones_indicadas solo si el texto dice cuántas porciones rinde la receta; si no, null.
- texto_original: la línea o celda del ingrediente tal como aparece, para poder auditar."""


class Cantidad(BaseModel):
    nivel: Nivel
    cantidad: Optional[float]
    unidad: Optional[str]


class Ingrediente(BaseModel):
    nombre: str
    cantidades: list[Cantidad]
    texto_original: str


class Receta(BaseModel):
    es_receta: bool
    nombre: Optional[str]
    porciones_indicadas: Optional[int]
    ingredientes: list[Ingrediente]
    preparacion: Optional[str]
    observaciones: Optional[str]


# ----------------------------------------------------------------------------
# Lectura y segmentación del PDF
# ----------------------------------------------------------------------------
def leer_lineas(pdf_path: Path):
    """Devuelve [(pagina, linea)] y la lista de páginas sin texto (posibles escaneos)."""
    lineas, sin_texto = [], []
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            texto = page.extract_text(layout=True) or ""
            if len(texto.strip()) < 20:
                sin_texto.append(i)
                continue
            for linea in texto.splitlines():
                if linea.strip():
                    lineas.append((i, linea.rstrip()))
    return lineas, sin_texto


def segmentar(lineas):
    """Corta el libro en segmentos, uno por cada aparición de 'Ingredientes'."""
    anclas = [i for i, (_, l) in enumerate(lineas) if ANCLA.match(l)]
    inicios = []
    for k, a in enumerate(anclas):
        piso = anclas[k - 1] + 1 if k else 0
        inicios.append(max(a - LINEAS_PREVIAS, piso))
    segmentos = []
    for k, ini in enumerate(inicios):
        # Cada segmento llega hasta el 'Ingredientes' de la siguiente receta, así que
        # incluye al final el título de la siguiente (el prompt le dice al modelo que lo ignore)
        # y nunca se pierde el final de la receta actual.
        fin = anclas[k + 1] if k + 1 < len(anclas) else len(lineas)
        texto = "\n".join(l for _, l in lineas[ini:fin])
        segmentos.append({
            "pagina_inicio": lineas[ini][0],
            "pagina_fin": lineas[fin - 1][0],
            "texto": texto[:MAX_CARACTERES_CHUNK],
            "truncado": len(texto) > MAX_CARACTERES_CHUNK,
        })
    return segmentos


# ----------------------------------------------------------------------------
# Llamada al LLM (con caché en disco)
# ----------------------------------------------------------------------------
def llamar_llm(client: genai.Client, texto: str) -> dict:
    respuesta = client.models.generate_content(
        model=MODELO,
        contents=texto,
        config=types.GenerateContentConfig(
            system_instruction=SISTEMA,
            response_mime_type="application/json",
            response_schema=Receta,
            max_output_tokens=4000,
        ),
    )
    if not respuesta.text:
        raise ValueError("Gemini devolvió una respuesta vacía")
    return json.loads(respuesta.text)


def extraer_con_cache(client: genai.Client, texto: str, cache_dir: Path) -> dict:
    clave = hashlib.sha256((MODELO + VERSION_ESQUEMA + texto).encode("utf-8")).hexdigest()
    ruta = cache_dir / f"{clave}.json"
    if ruta.exists():
        return json.loads(ruta.read_text(encoding="utf-8"))
    resultado = llamar_llm(client, texto)
    ruta.write_text(json.dumps(resultado, ensure_ascii=False), encoding="utf-8")
    return resultado


# ----------------------------------------------------------------------------
# Regla de porción (aquí, no en el LLM)
# ----------------------------------------------------------------------------
def elegir_cantidad(ing: Ingrediente):
    """Primaria si existe; si no, 'sin_nivel' (asumido primaria); si no, nada."""
    por_nivel = {c.nivel: c for c in ing.cantidades}
    if NIVEL_BASE in por_nivel:
        return por_nivel[NIVEL_BASE], "primaria"
    if "sin_nivel" in por_nivel:
        return por_nivel["sin_nivel"], "sin_nivel_asumido_primaria"
    return None, "no_disponible"


def filas_ingredientes(libro, receta_id, pagina, receta: Receta):
    porciones = receta.porciones_indicadas or 1
    asumidas = receta.porciones_indicadas is None
    filas, problemas = [], set()
    for ing in receta.ingredientes:
        cant, nivel_usado = elegir_cantidad(ing)
        cantidad = cant.cantidad if cant else None
        unidad = cant.unidad if cant else None
        por_porcion = cantidad / porciones if cantidad is not None else None
        escalada = (
            por_porcion * FACTOR_ADULTO_SOBRE_PRIMARIA
            if (por_porcion is not None and FACTOR_ADULTO_SOBRE_PRIMARIA)
            else None
        )
        if nivel_usado == "no_disponible":
            problemas.add("ingrediente_sin_cantidad_primaria")
        elif cantidad is None:
            problemas.add("cantidad_no_numerica")
        fila = {
            "libro": libro,
            "receta_id": receta_id,
            "pagina": pagina,
            "receta": receta.nombre,
            "porciones_receta": porciones,
            "porciones_asumidas": asumidas,
            "ingrediente": ing.nombre,
            "cantidad_receta": cantidad,
            "unidad": unidad,
            "cantidad_por_porcion": por_porcion,
            "nivel_usado": nivel_usado,
            "texto_original": ing.texto_original,
        }
        if FACTOR_ADULTO_SOBRE_PRIMARIA:
            fila["cantidad_por_porcion_adulto"] = escalada
        filas.append(fila)
    return filas, problemas


# ----------------------------------------------------------------------------
# Procesamiento por libro
# ----------------------------------------------------------------------------
def procesar_libro(pdf_path: Path, client: genai.Client, cache_dir: Path, hilos: int):
    libro = pdf_path.stem
    lineas, sin_texto = leer_lineas(pdf_path)
    segmentos = segmentar(lineas)
    revision = []
    if sin_texto:
        revision.append({"libro": libro, "receta_id": "", "motivo": "paginas_sin_texto",
                         "detalle": ",".join(map(str, sin_texto))})
    print(f"[{libro}] {len(segmentos)} segmentos, {len(sin_texto)} páginas sin texto", flush=True)

    def tarea(seg):
        return extraer_con_cache(client, seg["texto"], cache_dir)

    with ThreadPoolExecutor(max_workers=hilos) as ex:
        resultados = list(ex.map(lambda s: _seguro(tarea, s), segmentos))

    recetas, filas = [], []
    for k, (seg, res) in enumerate(zip(segmentos, resultados), start=1):
        receta_id = f"{libro}-{k:03d}"
        if seg["truncado"]:
            revision.append({"libro": libro, "receta_id": receta_id, "motivo": "texto_truncado", "detalle": ""})
        if isinstance(res, Exception):
            revision.append({"libro": libro, "receta_id": receta_id, "motivo": "error_llm", "detalle": str(res)[:200]})
            continue
        try:
            receta = Receta.model_validate(res)
        except ValidationError as e:
            revision.append({"libro": libro, "receta_id": receta_id, "motivo": "error_validacion", "detalle": str(e)[:200]})
            continue
        if not receta.es_receta:
            continue
        f, problemas = filas_ingredientes(libro, receta_id, seg["pagina_inicio"], receta)
        if not f:
            problemas.add("sin_ingredientes")
        for p in sorted(problemas):
            revision.append({"libro": libro, "receta_id": receta_id, "motivo": p, "detalle": receta.nombre or ""})
        filas.extend(f)
        recetas.append({
            "receta_id": receta_id,
            "libro": libro,
            "pagina_inicio": seg["pagina_inicio"],
            "pagina_fin": seg["pagina_fin"],
            **receta.model_dump(),
            "texto_crudo": seg["texto"],
        })
    return recetas, filas, revision


def _seguro(fn, arg):
    try:
        return fn(arg)
    except Exception as e:  # se registra en revision.csv y se sigue con el resto
        return e


# ----------------------------------------------------------------------------
def escribir_csv(ruta: Path, filas: list[dict], columnas: list[str]):
    with ruta.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=columnas)
        w.writeheader()
        w.writerows(filas)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("carpeta", type=Path, help="Carpeta con los PDFs")
    ap.add_argument("--salida", type=Path, default=Path("salida"))
    ap.add_argument("--libros", type=int, default=None, help="Procesar solo los primeros N libros (para pruebas)")
    ap.add_argument("--hilos", type=int, default=4)
    args = ap.parse_args()

    if not os.getenv("GEMINI_API_KEY"):
        sys.exit("Falta la variable de entorno GEMINI_API_KEY")

    args.salida.mkdir(parents=True, exist_ok=True)
    cache_dir = args.salida / "cache"
    cache_dir.mkdir(exist_ok=True)
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    pdfs = sorted(args.carpeta.glob("*.pdf"))
    if args.libros:
        pdfs = pdfs[: args.libros]
    if not pdfs:
        sys.exit(f"No se encontraron PDFs en {args.carpeta}")

    todas_recetas, todas_filas, toda_revision = [], [], []
    for pdf in pdfs:
        r, f, rev = procesar_libro(pdf, client, cache_dir, args.hilos)
        todas_recetas += r
        todas_filas += f
        toda_revision += rev

    with (args.salida / "recetas.jsonl").open("w", encoding="utf-8") as f:
        for r in todas_recetas:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    columnas = ["libro", "receta_id", "pagina", "receta", "porciones_receta", "porciones_asumidas",
                "ingrediente", "cantidad_receta", "unidad", "cantidad_por_porcion", "nivel_usado"]
    if FACTOR_ADULTO_SOBRE_PRIMARIA:
        columnas.append("cantidad_por_porcion_adulto")
    columnas.append("texto_original")
    escribir_csv(args.salida / "ingredientes.csv", todas_filas, columnas)
    escribir_csv(args.salida / "revision.csv", toda_revision, ["libro", "receta_id", "motivo", "detalle"])

    n_asumido = sum(1 for x in todas_filas if x["nivel_usado"] == "sin_nivel_asumido_primaria")
    print(f"\nListo: {len(todas_recetas)} recetas, {len(todas_filas)} ingredientes "
          f"({n_asumido} con porción sin nivel asumida como primaria), "
          f"{len(toda_revision)} casos en revision.csv")


if __name__ == "__main__":
    main()
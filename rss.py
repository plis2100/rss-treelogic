import hashlib
import re
import time
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

WEB_URL = "https://www.treelogic.com/es/noticias.html"
URL_RSS_GITHUB = (
    "https://raw.githubusercontent.com/"
    "plis2100/rss-treelogic/main/treelogic.xml"
)
ARCHIVO_RSS = Path("treelogic.xml")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "*/*;q=0.8"
    ),
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
}

MESES = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}


def limpiar_texto(texto):
    return re.sub(r"\s+", " ", texto or "").strip()


def escapar_xml(texto):
    texto = str(texto or "")
    return (
        texto.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def descargar_pagina():
    ultimo_error = None

    for intento in range(4):
        try:
            respuesta = requests.get(
                WEB_URL,
                headers=HEADERS,
                timeout=90,
                allow_redirects=True,
            )
            respuesta.raise_for_status()

            if not respuesta.content:
                raise RuntimeError(
                    "Treelogic devolvió una respuesta vacía"
                )

            return respuesta.content

        except (requests.RequestException, RuntimeError) as error:
            ultimo_error = error
            print(f"Intento {intento + 1} fallido: {error}")

            if intento < 3:
                time.sleep(5 + intento * 3)

    raise RuntimeError(
        f"No se pudo descargar Treelogic: {ultimo_error}"
    )


def obtener_fecha(texto):
    coincidencia = re.search(
        r"\b(\d{1,2})\s+de\s+"
        r"(enero|febrero|marzo|abril|mayo|junio|julio|agosto|"
        r"septiembre|octubre|noviembre|diciembre)"
        r"\s+de\s+(20\d{2})\b",
        texto.lower(),
    )

    if not coincidencia:
        return None

    dia = int(coincidencia.group(1))
    mes = MESES[coincidencia.group(2)]
    anio = int(coincidencia.group(3))

    return datetime(
        anio,
        mes,
        dia,
        12,
        0,
        0,
        tzinfo=timezone.utc,
    )


def obtener_secciones_noticia(titulo_elemento):
    seccion_inicial = titulo_elemento.find_parent("section")

    if not seccion_inicial:
        return []

    secciones = [seccion_inicial]
    siguiente = seccion_inicial.find_next_sibling("section")

    while siguiente and len(secciones) < 4:
        if siguiente.select_one("h3.mbr-section-title"):
            break

        secciones.append(siguiente)
        siguiente = siguiente.find_next_sibling("section")

    return secciones


def obtener_descripcion(secciones, titulo):
    parrafos = []

    for seccion in secciones:
        for parrafo in seccion.find_all("p"):
            texto = limpiar_texto(
                parrafo.get_text(" ", strip=True)
            )

            if not texto:
                continue

            if texto == titulo:
                continue

            if obtener_fecha(texto):
                continue

            if texto.lower() in {
                "más información",
                "mas información",
                "más informacion",
                "mas informacion",
            }:
                continue

            if len(texto) < 25:
                continue

            parrafos.append(texto)

    descripcion = " ".join(parrafos)

    if len(descripcion) > 1800:
        descripcion = (
            descripcion[:1797].rsplit(" ", 1)[0] + "..."
        )

    return descripcion or titulo


def obtener_enlace(secciones):
    for seccion in secciones:
        for enlace in seccion.find_all("a", href=True):
            texto = limpiar_texto(
                enlace.get_text(" ", strip=True)
            ).lower()

            if "información" in texto or "informacion" in texto:
                href = enlace.get("href", "").strip()

                if href:
                    return urljoin(WEB_URL, href)

    return WEB_URL


def obtener_noticias():
    contenido = descargar_pagina()
    soup = BeautifulSoup(
        contenido,
        "html.parser",
        from_encoding="utf-8",
    )

    noticias = []
    identificadores = set()

    for titulo_elemento in soup.select(
        "h3.mbr-section-title"
    ):
        titulo = limpiar_texto(
            titulo_elemento.get_text(" ", strip=True)
        )

        if not titulo:
            continue

        secciones = obtener_secciones_noticia(
            titulo_elemento
        )

        if not secciones:
            continue

        texto_secciones = limpiar_texto(
            " ".join(
                seccion.get_text(" ", strip=True)
                for seccion in secciones
            )
        )

        fecha = obtener_fecha(texto_secciones)

        if not fecha:
            continue

        enlace = obtener_enlace(secciones)
        descripcion = obtener_descripcion(
            secciones,
            titulo,
        )

        guid = hashlib.sha256(
            (
                titulo
                + "|"
                + fecha.strftime("%Y-%m-%d")
            ).encode("utf-8")
        ).hexdigest()

        if guid in identificadores:
            continue

        identificadores.add(guid)

        noticias.append(
            {
                "titulo": titulo,
                "fecha": fecha,
                "descripcion": descripcion,
                "enlace": enlace,
                "guid": guid,
            }
        )

    if not noticias:
        raise RuntimeError(
            "No se encontraron noticias de Treelogic"
        )

    noticias.sort(
        key=lambda noticia: noticia["fecha"],
        reverse=True,
    )

    return noticias


def crear_rss(noticias):
    ultima_fecha = noticias[0]["fecha"]
    elementos = []

    for noticia in noticias:
        elementos.append(
            f"""    <item>
      <title>{escapar_xml(noticia["titulo"])}</title>
      <link>{escapar_xml(noticia["enlace"])}</link>
      <guid isPermaLink="false">{noticia["guid"]}</guid>
      <pubDate>{format_datetime(noticia["fecha"])}</pubDate>
      <description>{escapar_xml(noticia["descripcion"])}</description>
    </item>"""
        )

    rss = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"
     xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>Treelogic - Noticias</title>
    <link>{escapar_xml(WEB_URL)}</link>
    <description>Últimas noticias publicadas por Treelogic</description>
    <language>es-es</language>
    <lastBuildDate>{format_datetime(ultima_fecha)}</lastBuildDate>
    <atom:link href="{escapar_xml(URL_RSS_GITHUB)}"
               rel="self"
               type="application/rss+xml"/>
{chr(10).join(elementos)}
  </channel>
</rss>
"""

    ARCHIVO_RSS.write_text(
        rss,
        encoding="utf-8",
        newline="\n",
    )

    print(f"RSS creada: {ARCHIVO_RSS}")
    print(f"Noticias encontradas: {len(noticias)}")
    print(
        "Última noticia:",
        noticias[0]["fecha"].strftime("%d/%m/%Y"),
        "-",
        noticias[0]["titulo"],
    )


def main():
    noticias = obtener_noticias()
    crear_rss(noticias)


if __name__ == "__main__":
    main()

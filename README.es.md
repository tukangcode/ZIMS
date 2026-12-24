# ![ZIMS — ZIM Maker Studio](assets/zims-header.png)

### Reconocimientos y agradecimientos especiales

Gracias a quienes mantienen estos proyectos y nos ayudan a convertir sitios web, libros y archivos multimedia en bibliotecas sin conexión.

<table>
  <tr>
    <td align="center" width="140"><a href="https://github.com/yt-dlp/yt-dlp"><img src="https://avatars.githubusercontent.com/u/79589310?v=4" width="40" alt="yt-dlp"><br><b>yt-dlp</b></a><br><sub>Descargas</sub></td>
    <td align="center" width="140"><a href="https://ffmpeg.org/"><img src="https://avatars.githubusercontent.com/u/729418?v=4" width="40" alt="FFmpeg"><br><b>FFmpeg</b></a><br><sub>Audio y vídeo</sub></td>
    <td align="center" width="140"><a href="https://github.com/openzim/libzim"><img src="assets/libzim-book.svg" width="40" alt="libzim"><br><b>libzim</b></a><br><sub>Lectura y escritura ZIM</sub></td>
    <td align="center" width="140"><a href="https://kiwix.org/"><img src="https://avatars.githubusercontent.com/u/826219?v=4" width="40" alt="Kiwix"><br><b>Kiwix</b></a><br><sub>Lectura sin conexión</sub></td>
    <td align="center" width="140"><a href="https://openzim.org/"><img src="https://avatars.githubusercontent.com/u/26540839?v=4" width="40" alt="openZIM"><br><b>openZIM</b></a><br><sub>Formato y herramientas ZIM</sub></td>
  </tr>
</table>

<details>
<summary>También agradecemos a los equipos de</summary>

[Python](https://www.python.org/) · [python-libzim](https://github.com/openzim/python-libzim) · [lxml](https://lxml.de/) · [Pillow](https://python-pillow.org/) · [pypdf](https://github.com/py-pdf/pypdf) · [PyMuPDF](https://github.com/pymupdf/PyMuPDF) · [psutil](https://github.com/giampaolo/psutil) · [cryptography](https://cryptography.io/) · [prompt_toolkit](https://github.com/prompt-toolkit/python-prompt-toolkit) · [Termux](https://termux.dev/) · [AppImage](https://appimage.org/).

</details>

---

[English](README.md) · [Bahasa Indonesia](README.id.md) · [Español](README.es.md) · [简体中文](README.zh-CN.md) · [Русский](README.ru.md)

**[Nueva versión preliminar · Windows + Linux + Termux · 2.3.3 Beta 2](https://github.com/tukangcode/ZIMS/releases/tag/v2.3.3-beta.2)** · **[Changelog](CHANGELOG.md#es)** · [Galería](SHOWCASE.md) · [Solución de problemas de Linux](packaging/linux/README.md)

ZIMS crea archivos ZIM de vídeos, audio, libros y sitios web para leerlos sin conexión en [Kiwix](https://kiwix.org/). **Código fuente 2.3.3** · [Cambios](CHANGELOG.md#es) · [Versión anterior](https://github.com/tukangcode/ZIMS/tree/backup/pre-v2.3.3)

## Instalación

- **Windows x64**. Comprueba la versión en [Releases](https://github.com/tukangcode/ZIMS/releases). Extrae el paquete portátil completo en una carpeta con permisos de escritura. Conserva `bin` y `runtime` junto a `ZIM_Maker_Kit.exe` y abre el ejecutable. El ZIP del código fuente no incluye esos componentes.
- **Linux experimental**. En Debian, instala las dependencias y ejecuta los comandos de abajo desde la carpeta del proyecto. El primer inicio necesita internet.

```bash
sudo apt install python3 python3-venv ffmpeg kiwix-tools
sh run-linux.sh
```

## Primer archivo

1. En el Hub, pulsa **Start** y **Open UI** en el módulo deseado. Selecciona Español en cada interfaz.
2. En **Lilith**, pega una URL de canal o un `@handle`. Elige Vídeos, Shorts o ambos. Si falla el identificador, pega un vídeo público del autor y activa **Canal desde enlace de vídeo**.
3. Elige **Una página** para probar. Para 125 vídeos a 50 por página, añade las páginas 1, 2 y 3 sin duplicados y conserva 25 de la última. **Desde lo último hasta la fecha** incluye el día elegido y se detiene al encontrar una publicación anterior por pestaña. Si el orden cambia, pueden faltar vídeos. **Obtener todo** admite 10 000 entradas por pestaña. Los filtros solo cambian la vista. Comprueba la selección antes de crear el ZIM.
4. Los subtítulos, metadatos y hasta 100 comentarios principales son opcionales. La caché se conserva por defecto. Tras verificar el ZIM puedes borrarla de inmediato o usar una cuenta atrás cancelable de 30 segundos. Consérvala para volver a empaquetar sin conexión.
5. En **Luna → PDF y EPUB**, añade una carpeta, elige el diseño y activa las miniaturas si quieres. Se usa la primera página del PDF o la portada del EPUB. En Linux, instala PyMuPDF en el entorno del proyecto para las portadas PDF.
6. Para sitios web, empieza con 20 páginas y profundidad 2. La portada tiene profundidad 0, una categoría enlazada 1 y su artículo 2. El muestreo solo mide HTML. Para todo el sitio, activa los mapas del sitio y revisa los límites. Luna usa robots.txt solo para localizar mapas. No ejecuta JavaScript.
7. Verifica el archivo en **Archive Integrity Check** del Hub y ábrelo con Kiwix o Terra. Comparte por LAN solo en redes de confianza, ya que la biblioteca queda accesible sin contraseña. Cuando terminen las tareas, pulsa **Stop all & exit**. Cerrar la pestaña deja los servidores activos.

## Código fuente en Windows

Para usar 2.3.3 si el paquete publicado es anterior, instala Python 3.10 o superior. Coloca FFmpeg, yt-dlp, kiwix-serve y kiwix-manage en `bin` o en el PATH y ejecuta en PowerShell los comandos siguientes.

```powershell
git clone https://github.com/tukangcode/ZIMS.git
cd ZIMS
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -X utf8 zmk_main.py hub
```

Archiva solo contenido autorizado. El código se distribuye bajo GPL-3.0-or-later, sin garantía. Consulta [licencias](LICENSES/) y la [documentación completa en inglés](README.md).

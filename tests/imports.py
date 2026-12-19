"""End-to-end imports with synthetic local content only."""
from pathlib import Path
import sys, os, tempfile, subprocess
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'luna')]
from libzim.reader import Archive
with tempfile.TemporaryDirectory() as d:
    os.environ.update(LUNA_DATA_DIR=d+'/luna',LILITH_DATA_DIR=d+'/lilith')
    from engines.m1_html_stitcher.stitcher import run_stitcher
    from engines.m5_documents.documents import build_documents_library
    from lilith import pipeline as media
    from hub.sneakernet import verify_zim
    out=Path(d)
    for fn,name,content in [(run_stitcher,'data.html','<html><title>Belajar</title><body><h1>Bahasa</h1><p>Testing a locally generated HTML lesson with a paragraph about the solar system and its planets.</p></body></html>'),
                              (build_documents_library,'buku.txt','Membaca buku bersama Luna. Offline classroom exercise.')]:
        res=fn('lesson','Lesson',uploaded_files=[dict(name=name,content=content)])
        assert verify_zim(res['path'])['ok']
        print(name,'OK')
    try:
        import pymupdf
    except ImportError:
        print('PyMuPDF optional PDF fixture unavailable')
    else:
        from engines.m5_documents.documents import _extract_pdf_text
        with pymupdf.open() as doc:
            doc.new_page().insert_text((72,72),'Luna reads with Lilith')
            doc.save(str(out/'manual.pdf'))
        assert 'Luna reads with Lilith' in _extract_pdf_text(str(out/'manual.pdf'))['text']
        pdf=build_documents_library('pdf','PDF',folder_path=d)
        assert verify_zim(pdf['path'])['ok']
        print('PDF extraction & archive OK')
    wave=out/'demo.wav'
    subprocess.run([media.FFMPEG,'-loglevel','error','-f','lavfi','-i','sine=frequency=440:duration=1',str(wave)],check=True)
    video=media.scan_local_media_folder(d)['videos'][0]
    ws=media.prepare_workspace('course')
    media.fetch_video(video['id'],ws,title='Test recording',local_path=str(wave),audio_only=True)
    media.build_manifest(ws,'Test recording',videos_spec=[video])
    res=media.build_zim(str(out/'test.zim'),ws,'Test recording','rec')
    assert verify_zim(res['path'])['ok'] and wave.is_file()
    a=Archive(res['path'])
    assert a.has_entry_by_path('videos/'+video['id']+'.m4a')
    del a
    print('WAV to AAC to ZIM OK')

# محوّل يوتيوب إلى MP3 (YouTube to MP3)

تطبيق ويب محلي بسيط لتحويل فيديوهات وقوائم تشغيل يوتيوب إلى ملفات MP3.

## الميزات
- اختيار جودة الصوت (`128` / `192` / `256` / `320` kbps).
- دعم تحميل قوائم التشغيل كاملة داخل ملف `ZIP`.
- تضمين صورة الفيديو واسم القناة (Metadata) داخل ملف الـ MP3.
- معاينة الفيديو أو القائمة قبل التحميل مع شريط تقدّم مباشر.

## التشغيل محلياً على جهازك

1. تأكد من تثبيت **Python 3.10+** و **FFmpeg**:
   - **Windows**: `winget install Gyan.FFmpeg`
   - **macOS**: `brew install ffmpeg`
   - **Linux (Ubuntu/Debian)**: `sudo apt install ffmpeg`

2. ثبّت المكتبات المطلوبة:
   ```bash
   pip install -r requirements.txt
   ```

3. شغّل السيرفر:
   ```bash
   uvicorn app:app --host 127.0.0.1 --port 8000
   ```

4. افتح المتصفح على: `http://127.0.0.1:8000`

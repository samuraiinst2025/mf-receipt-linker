import Vision
import Quartz
from AppKit import NSData, NSImage, NSURL, NSBitmapImageRep, NSCalibratedRGBColorSpace
from Quartz import PDFDocument
import re
from datetime import datetime
import os

class VisionOCR:
    def __init__(self):
        pass

    def extract_text(self, file_path):
        """
        Vision APIを使用して画像またはPDFからテキストを抽出する
        """
        abs_path = os.path.abspath(file_path)
        url = NSURL.fileURLWithPath_(abs_path)
        
        ext = os.path.splitext(file_path)[1].lower()
        
        if ext == '.pdf':
            return self._extract_from_pdf(url)
        else:
            return self._extract_from_image(url)

    def _extract_from_pdf(self, url):
        doc = PDFDocument.alloc().initWithURL_(url)
        if not doc:
            print(f"    [OCR Error] Could not open PDF: {url.path()}")
            return ""
            
        all_text = []
        for i in range(doc.pageCount()):
            page = doc.pageAtIndex_(i)
            rect = page.boundsForBox_(Quartz.kPDFDisplayBoxMediaBox)
            size = rect.size
            if size.width <= 0 or size.height <= 0:
                continue
                
            scale = 4.0 # 高解像度 (288dpi相当) でレンダリング
            render_size = Quartz.CGSize(size.width * scale, size.height * scale)
            image = page.thumbnailOfSize_forBox_(render_size, Quartz.kPDFDisplayBoxMediaBox)
            
            if image:
                tiff_data = image.TIFFRepresentation()
                if tiff_data:
                    # 1: Up, 6: Right (90CW), 8: Left (90CCW)
                    for orient in [1, 6, 8]:
                        all_text.append(self._perform_vision_ocr(tiff_data, orientation=orient))
        
        return "\n".join(all_text)

    def _extract_from_image(self, url):
        image = NSImage.alloc().initWithContentsOfURL_(url)
        if not image:
            image_data = NSData.dataWithContentsOfURL_(url)
            if image_data:
                return "\n".join([self._perform_vision_ocr(image_data, orientation=o) for o in [1, 6, 8]])
            return ""
        
        tiff_data = image.TIFFRepresentation()
        if tiff_data:
            return "\n".join([self._perform_vision_ocr(tiff_data, orientation=o) for o in [1, 6, 8]])
        return ""

    def _perform_vision_ocr(self, image_data, orientation=1):
        # Vision request
        request = Vision.VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        request.setUsesLanguageCorrection_(True)
        request.setRecognitionLanguages_(["ja-JP", "en-US"])

        # orientation: 1=Up, 3=Down, 6=Right(90CW), 8=Left(90CCW)
        handler = Vision.VNImageRequestHandler.alloc().initWithData_orientation_options_(image_data, orientation, None)
        success, error = handler.performRequests_error_([request], None)

        if not success:
            print(f"    [OCR Error] Vision failed: {error}")
            return ""

        results = request.results()
        text_lines = []
        for r in results:
            # 上位3つの候補を取得して結合する (読み間違い対策)
            candidates = r.topCandidates_(3)
            for cand in candidates:
                text_lines.append(cand.string())
        
        return "\n".join(text_lines)

    def parse_receipt_data(self, text, default_year=None):
        """
        テキストから日付と金額を抽出する (複数の候補を返す)
        """
        if not text:
            return None, []

        lines = text.split("\n")
        
        # 読み間違いを修正するヘイリスティクス (★->4, *->7, |->1 など)
        cleaned_lines = []
        for line in lines:
            # 記号を数字に読み替える
            l = line.replace('★', '4').replace('★', '4').replace('*', '7').replace('|', '1').replace('l', '1').replace('I', '1')
            cleaned_lines.append(l)
        lines = cleaned_lines

        # 日付の抽出 (OCRエラーを考慮して # も許容)
        # 年が省略されている場合 (MM/DD, MM月DD日)
        short_date_pattern = re.compile(r'(\d{1,2})[/\-月.．](\d{1,2})[/\-日]?')
        
        # 数字と思われる並びを広く捉えるパターン
        amount_pattern = re.compile(r'([\\￥]?\s?[\d\s,]{3,})')
        # 法人番号 or インボイス登録番号 (T + 13桁数字) を除外するためのパターン
        registration_pattern = re.compile(r'[T\d]{13,}')

        found_date = None
        amounts = set()

        for line in lines:
            # フル日付 (年#月なども許容)
            date_match = re.search(r'(\d{4})[/\-年#](\d{1,2})[/\-月](\d{1,2})', line)
            if date_match and not found_date:
                try:
                    y, m, d = date_match.groups()
                    im, id = int(m), int(d)
                    if 1 <= im <= 12 and 1 <= id <= 31:
                        found_date = f"{y}/{im:02d}/{id:02d}"
                except:
                    pass
            
            # 短縮日付
            if not found_date and default_year:
                short_match = short_date_pattern.search(line)
                if short_match:
                    try:
                        m, d = short_match.groups()
                        im, id = int(m), int(d)
                        if 1 <= im <= 12 and 1 <= id <= 31:
                            found_date = f"{default_year}/{im:02d}/{id:02d}"
                    except:
                        pass
            
            # 金額候補の収集
            for match in amount_pattern.finditer(line):
                val_str = match.group(1)
                clean_val = re.sub(r'[^\d]', '', val_str)
                if clean_val and 3 <= len(clean_val) <= 10:
                    # 法人番号（13桁）は除外
                    if registration_pattern.fullmatch(clean_val):
                        continue
                    
                    val = int(clean_val)
                    # 7桁の数字（郵便番号など）や1,000,000円を超える大きな数字を除外
                    if val >= 1000000:
                        continue
                    if val > 0:
                        amounts.add(val)

        # 降順でリスト化 (大きい数字＝合計金額 である可能性が高いため)
        sorted_amounts = sorted(list(amounts), reverse=True)
        return found_date, sorted_amounts

if __name__ == "__main__":
    # テスト用
    import sys
    if len(sys.argv) > 1:
        ocr = VisionOCR()
        t = ocr.extract_text(sys.argv[1])
        d, a = ocr.parse_receipt_data(t)
        print(f"Date: {d}")
        print(f"Amount: {a}")
        print("--- Full Text ---")
        print(t)

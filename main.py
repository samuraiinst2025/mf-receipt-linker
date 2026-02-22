import os
import sys
import pandas as pd
from vision_ocr import VisionOCR
from matcher import ReceiptMatcher
import argparse
import shutil

def main():
    parser = argparse.ArgumentParser(description='MF Receipt Linker')
    parser.add_argument('--year', required=True, help='Year (e.g. 2025)')
    parser.add_argument('--month', required=True, help='Month (e.g. 01)')
    parser.add_argument('--csv', help='Path to MF journal CSV file')
    # APIモードは今後実装
    # parser.add_argument('--api', action='store_true', help='Use MF API')
    
    args = parser.parse_args()

    year = args.year
    month = args.month
    
    # iCloud フォルダパスの構築
    base_path = f"/Users/yoshitomi/Library/Mobile Documents/com~apple~CloudDocs/{year}/Receipt/{month}"
    
    if not os.path.exists(base_path):
        print(f"Error: Folder not found: {base_path}")
        return

    print(f"Scanning folder: {base_path}")

    # 仕分けフォルダを初期化 (空にする)
    attached_dir = os.path.join(base_path, "添付済")
    unattached_dir = os.path.join(base_path, "未添付")
    
    print(f"Initializing organization folders...")
    for d in [attached_dir, unattached_dir]:
        if os.path.exists(d):
            try:
                shutil.rmtree(d)
                print(f"  - Cleared: {os.path.basename(d)}")
            except Exception as e:
                print(f"  - Warning: Could not clear {os.path.basename(d)}: {e}")
        os.makedirs(d, exist_ok=True)
    
    ocr = VisionOCR()
    receipt_data_list = []
    all_scan_results = [] # [(full_path, filename)] を保持

    for root, dirs, files in os.walk(base_path):
        # ルート直下の「添付済」「未添付」フォルダだけをスキップする。
        # サブフォルダ内にある同名フォルダの内容は、ソースとしてスキャン対象に含める。
        if root == attached_dir or root == unattached_dir:
            continue

        for filename in files:
            if filename.lower().endswith(('.png', '.jpg', '.jpeg', '.pdf')):
                file_path = os.path.join(root, filename)
                all_scan_results.append((file_path, filename))
                
                print(f"Processing: {os.path.relpath(file_path, base_path)}...")
                
                text = ocr.extract_text(file_path)
                date, amounts = ocr.parse_receipt_data(text, default_year=year)
                
                # デバッグログを表示
                preview = text.replace('\n', ' ')[:100]
                print(f"  -> OCR Text: {preview}...")
                print(f"  -> Parsed: Date={date}, Amounts={amounts}")
                
                if date or amounts:
                    receipt_data_list.append({
                        'path': file_path,
                        'date': date,
                        'amounts': amounts
                    })
                else:
                    print(f"  -> Could not parse data from {filename}")

    if not args.csv:
        print("CSV path not provided. Data extracted but no matching performed.")
        for r in receipt_data_list:
            print(r)
        return

    # MF CSVの読み込み (SJIS or UTF-8-sig)
    try:
        journal_df = pd.read_csv(args.csv, encoding='shift_jis')
    except:
        journal_df = pd.read_csv(args.csv, encoding='utf-8-sig')

    print(f"Loaded journal data: {len(journal_df)} entries")

    matcher = ReceiptMatcher(journal_df)
    result_df = matcher.match(receipt_data_list)

    output_path = os.path.join(base_path, f"matched_journal_{year}_{month}.csv")
    result_df.to_csv(output_path, index=False, encoding='utf-8-sig')
    print(f"Done! Results saved to {output_path}")

    # 紐付いたファイル名のセットを作成
    attached_paths = set()
    for col in ['添付ファイル', '候補ファイル']:
        if col in result_df.columns:
            # 空文字やNaNを除去してリストアップ
            for val in result_df[col]:
                if pd.isna(val) or str(val).strip() == "" or str(val).strip() == "nan":
                    continue
                # 候補ファイルはカンマ区切りの可能性がある
                paths = [p.strip() for p in str(val).split(',') if p.strip()]
                attached_paths.update(paths)

    print(f"\nSorting files into folders (Copy Mode)...")
    print(f"  [Debug] Total attached/candidate files identified: {len(attached_paths)}")
    
    for full_path, filename in all_scan_results:
        # 初期化で削除されたファイル（過去のコピー）はスキップ
        if not os.path.exists(full_path):
            continue
            
        # フルパスで判定を行う
        if full_path in attached_paths:
            target_path = os.path.join(attached_dir, filename)
            tag = "Attached"
        else:
            target_path = os.path.join(unattached_dir, filename)
            tag = "Unattached"
        
        try:
            # 同名ファイルがある場合は名前を変える
            if os.path.exists(target_path):
                base, ext = os.path.splitext(filename)
                target_path = os.path.join(os.path.dirname(target_path), f"{base}_dup{ext}")
            
            # コピー保存 (元のファイルは維持)
            shutil.copy2(full_path, target_path)
            print(f"  -> [{tag}] {filename}")
        except Exception as e:
            print(f"    [Error] Failed to copy {filename}: {e}")

    print("\nAll tasks completed!")

if __name__ == "__main__":
    main()

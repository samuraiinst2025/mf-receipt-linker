import pandas as pd
import os

class ReceiptMatcher:
    def __init__(self, journal_df):
        """
        journal_df: マネーフォワードの仕訳データ (DataFrame)
        """
        self.journal_df = journal_df
        # 紐付け用カラムの初期化
        if '添付ファイル' not in self.journal_df.columns:
            self.journal_df['添付ファイル'] = ""
        if '候補ファイル' not in self.journal_df.columns:
            self.journal_df['候補ファイル'] = ""
            
        # 日付の正規化 (YYYY/MM/DD 形式に統一)
        if '取引日' in self.journal_df.columns:
            try:
                temp_date = pd.to_datetime(self.journal_df['取引日'], errors='coerce')
                mask = temp_date.notna()
                self.journal_df.loc[mask, '取引日'] = temp_date[mask].dt.strftime('%Y/%m/%d')
                print(f"  [Matcher] Normalized {mask.sum()} dates.")
                if mask.sum() > 0:
                    d_min = self.journal_df.loc[mask, '取引日'].min()
                    d_max = self.journal_df.loc[mask, '取引日'].max()
                    print(f"  [Matcher] Journal date range: {d_min} to {d_max}")
                else:
                    print(f"  [Matcher Warning] No valid dates found in '取引日' column.")
            except Exception as e:
                print(f"    [Matcher Warning] Date normalization failed: {e}")

        # 金額カラムを特定
        self.amount_cols = []
        for col in self.journal_df.columns:
            if any(k in col for k in ['金額', 'amount', '価額', '円']):
                if col in ['取引日', '摘要', 'タグ', 'メモ', '添付ファイル', '候補ファイル']:
                    continue
                self.amount_cols.append(col)
                # 数値型に変換
                try:
                    s = self.journal_df[col].astype(str).str.replace(r'[^\d.-]', '', regex=True)
                    self.journal_df[col] = pd.to_numeric(s, errors='coerce')
                except:
                    pass
        
        print(f"  [Matcher] Amount columns detected: {self.amount_cols}")
        all_journal_amounts = set()
        for col in self.amount_cols:
            valid_vals = self.journal_df[col].dropna()
            if not valid_vals.empty:
                # 0以外の値を収集
                non_zero = [v for v in valid_vals if v != 0]
                all_journal_amounts.update(non_zero)
                print(f"    - {col}: min={valid_vals.min()}, max={valid_vals.max()}, non-zero count={len(non_zero)}")
            else:
                print(f"    - {col}: No valid numeric data found.")
        
        # デバッグ: ユニークな金額を表示 (多すぎない場合のみ)
        sorted_amounts = sorted(list(all_journal_amounts))
        if len(sorted_amounts) < 100:
            print(f"  [Matcher Debug] Unique amounts in journal: {sorted_amounts}")
        else:
            print(f"  [Matcher Debug] Too many unique amounts ({len(sorted_amounts)}), showing first 50: {sorted_amounts[:50]}")

    def match(self, receipt_data_list):
        """
        receipt_data_list: [{'path': str, 'date': str, 'amounts': list}, ...]
        """
        if not receipt_data_list:
            print("  [Matcher] No receipt data to match.")
            return self.journal_df

        for receipt in receipt_data_list:
            r_date = receipt['date']
            r_amounts = receipt.get('amounts', [])
            r_path = receipt['path']

            if not r_amounts:
                continue

            # 1. 日付と金額の両方が一致するものを探す（完全一致）
            linked = False
            r_date_norm = ""
            if r_date:
                try:
                    r_date_norm = pd.to_datetime(r_date).strftime('%Y/%m/%d')
                except:
                    r_date_norm = r_date

            for r_amount in r_amounts:
                try:
                    r_amount_val = float(r_amount)
                except:
                    continue
                
                # デバッグ: 10680のケースを特に詳細に追跡
                is_debug_target = (abs(r_amount_val - 10680) < 1)
                
                query_exact = pd.Series([False] * len(self.journal_df))
                for col in self.amount_cols:
                    amt_col = self.journal_df[col].fillna(0).astype(float)
                    # 絶対値一致 または そのまま一致
                    amt_match = (amt_col.abs() == r_amount_val) | (amt_col == r_amount_val)
                    
                    date_match = pd.Series([False] * len(self.journal_df))
                    if r_date_norm:
                        # 文字列での完全一致だけでなく、柔軟な比較を検討
                        date_match = (self.journal_df['取引日'] == r_date_norm)
                    
                    col_query = amt_match & date_match
                    query_exact |= col_query

                    if is_debug_target:
                        # 金額が一致している行があるか確認
                        matching_amt_rows = self.journal_df[amt_match]
                        if not matching_amt_rows.empty:
                            for idx_debug in matching_amt_rows.index:
                                j_date = self.journal_df.at[idx_debug, '取引日']
                                print(f"    [Exact Debug] 10680 Found at Row {idx_debug}: Journal Date:'{j_date}' vs OCR Date:'{r_date_norm}' (Match: {j_date == r_date_norm})")

                exact_match = self.journal_df[query_exact]
                if not exact_match.empty:
                    for idx in exact_match.index:
                        if not self.journal_df.at[idx, '添付ファイル']:
                            self.journal_df.at[idx, '添付ファイル'] = r_path
                            linked = True
                            print(f"    [Match Success] Exact: {r_date_norm}, {r_amount_val} -> Row {idx} (File: {os.path.basename(r_path)})")
                            break
                if linked:
                    break
            
            if linked:
                continue

            # 2. 金額だけで一致するものを探す（候補）
            if not linked:
                for r_amount in r_amounts:
                    try:
                        r_amount_val = float(r_amount)
                        if r_amount_val < 300: # あまりに小さい金額はノイズが多いためスキップ
                            continue
                    except:
                        continue
                    
                    # A. 完全な金額一致
                    query_amt = pd.Series([False] * len(self.journal_df))
                    for col in self.amount_cols:
                        amt_col = self.journal_df[col].fillna(0).astype(float)
                        col_query = (amt_col.abs() == r_amount_val) | (amt_col == r_amount_val)
                        query_amt |= col_query
                    
                    # B. 部分一致/内訳一致 (摘要欄に金額が含まれているか)
                    # ※ これ単体だと暴発するため、日付が一致する場合のみに限定するか、より厳格にする
                    query_memo = pd.Series([False] * len(self.journal_df))
                    if '摘要' in self.journal_df.columns:
                        # 4桁以上の数字のみを対象にするなど、判定を厳しく
                        if r_amount_val >= 1000:
                            query_memo = self.journal_df['摘要'].astype(str).str.contains(str(int(r_amount_val)))
                            if r_date_norm: # 日付まで一致すればかなり有力
                                query_memo &= (self.journal_df['取引日'] == r_date_norm)

                    # C. 近似一致 (±2% 程度の極めて狭い範囲にする - 消費税誤差やOCR読み間違い)
                    query_prox = pd.Series([False] * len(self.journal_df))
                    tolerance = 0.02 # 5%から2%に絞る
                    if r_amount_val >= 1000: # 1000円以下の近似値は判定が難しいため除外
                        for col in self.amount_cols:
                            amt_col = self.journal_df[col].fillna(0).astype(float).abs()
                            prox_query = (amt_col > 0) & (amt_col * (1 - tolerance) <= r_amount_val) & (r_amount_val <= amt_col * (1 + tolerance))
                            if r_date_norm: # 日付の一致を条件に加えることで精度を大幅に上げる
                                prox_query &= (self.journal_df['取引日'] == r_date_norm)
                            query_prox |= prox_query

                    # 候補として統合 (優先度: 金額一致 > メモ一致 > 近似一致)
                    all_candidates_query = query_amt | query_memo | query_prox
                    amount_match = self.journal_df[all_candidates_query]

                    if not amount_match.empty:
                        for idx in amount_match.index:
                            if not self.journal_df.at[idx, '添付ファイル']:
                                match_type = "Amount" if query_amt[idx] else ("Memo" if query_memo[idx] else "Proximity")
                                
                                existing_candidates = str(self.journal_df.at[idx, '候補ファイル'])
                                if existing_candidates and existing_candidates not in ["nan", "", "None"]:
                                    if r_path not in existing_candidates:
                                        # 候補が多すぎると逆に使いにくいため、3つまでに制限
                                        if existing_candidates.count(',') < 3:
                                            self.journal_df.at[idx, '候補ファイル'] = f"{existing_candidates}, {r_path}"
                                else:
                                    self.journal_df.at[idx, '候補ファイル'] = r_path
                                
                                print(f"    [Candidate Success] ({match_type}) Receipt:{r_amount_val} vs Journal:{[self.journal_df.at[idx, c] for c in self.amount_cols]} -> Row {idx}")
                
        return self.journal_df

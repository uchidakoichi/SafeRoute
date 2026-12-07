# 判断待ち（SafeRoute）

1. ~~Cloudflare への公開~~ 済み（2026-12-08、https://saferoute.uchidakoichi.workers.dev ）。以前の記載: `npx wrangler login` でのログイン、または Cloudflare のダッシュボードで Workers Builds を Private リポジトリ `SafeRoute` につなぐ作業が必要。公開してよいか。
2. ~~国土地理院の住所検索 API（msearch.gsi.go.jp）の利用条件は公式ページで確認できなかった（2026-12-08）。市民向け公開でこのまま使うか、住所検索を外すか。~~ 決定（2026-12-08）: 地理院の住所検索は使わず、OSM の地名を同梱して端末の中で引く（README「地名検索の決定」）。

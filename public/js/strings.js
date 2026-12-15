// 画面の文言（すべてここに置く）
export const S = {
  appName: "安全ナビ",
  appTagline: "事故の少ない道を探す",
  notice: (years) =>
    years
      ? `全国（離島どうしの経路は除く）で使えます。過去の人身事故のデータ（${years[0]}〜${years[1]}年）に基づく目安です。安全を保証するものではありません。`
      : "全国（離島どうしの経路は除く）で使えます。過去の人身事故のデータに基づく目安です。安全を保証するものではありません。",

  modeLegend: "移動のしかた",
  modes: { foot: "歩き", bike: "自転車", car: "車" },
  // 「〜で通れる道」の言い方
  modeBy: { foot: "歩いて", bike: "自転車で", car: "車で" },

  categoriesLegend: "避ける事故の種類",
  categories: { 1: "歩行者が関わる事故", 2: "自転車が関わる事故", 4: "車・バイクが関わる事故" },
  timeLegend: "事故が起きた時間帯",
  weatherLegend: "事故が起きたときの天候",
  dayLegend: "事故が起きた曜日",
  // 区画ファイルの accDay と同じ番号
  dayNames: { 1: "月", 2: "火", 4: "水", 8: "木", 16: "金", 32: "土", 64: "日", 128: "祝日" },
  dayHelp: "祝日・振替休日の事故は「祝日」だけに入り、曜日には入りません。",
  // config.js の TIME_BITS・WEATHER_BITS と同じ番号
  condNames: { 1: "昼－明", 2: "昼－昼", 4: "昼－暮", 8: "夜－暮", 16: "夜－夜", 32: "夜－明", 64: "晴", 128: "曇", 256: "雨", 512: "霧", 1024: "雪" },
  // 設定の欄で、区分の名前に意味を添えたもの（警察庁のコード表の説明）
  condLabels: {
    1: "昼－明（日の出の後1時間）", 2: "昼－昼（それ以外の昼間）", 4: "昼－暮（日の入りの前1時間）",
    8: "夜－暮（日の入りの後1時間）", 16: "夜－夜（それ以外の夜間）", 32: "夜－明（日の出の前1時間）",
  },
  timeHelp: "警察庁の「昼夜」の6つの区分です。日の出と日の入りを境に分けています。",
  condHelp: "選んだ時間帯・曜日・天候に起きた事故だけを、避けて、数えて、地図に出します。絞るほど数える事故が減り、ルートの差は出にくくなります。",

  safetyLegend: "安全重視度",
  safetyMin: "距離を優先",
  safetyMax: "事故を避ける",
  safetyValue: (lv, max) => `${lv + 1} / ${max + 1}`,
  gmapsOpen: "Googleマップで渋滞込みの時間を見る",
  gmapsHelp: "事故を避けるルートの途中（3か所まで）を経由地にして、Googleマップを開きます。道順と時間はGoogleが決めるので、ここのルートと違う道になることがあります。押すと、出発地・目的地・経由地の座標がGoogleに送られます（押さなければ送りません）。",
  safetyHelp: "動かすと探し直します。右へ動かすほど、遠回りしてでも事故の多い道を避けます（遠回りは下の上限まで）。",
  detourLabel: "遠回りの上限",
  detourOption: (x) => `最短の${x}倍まで`,
  detourHelp: "事故を避けるルートの長さ（車は時間）を、最短の何倍まで許すかです。大きくすると、より事故の少ない道を選べることがありますが、遠回りになります。",

  fromLegend: "出発地",
  toLegend: "目的地",
  pointUnset: "未設定",
  pointCurrent: "現在地",
  pointPicked: (lat, lon) => `地図で選んだ地点（${lat.toFixed(5)}, ${lon.toFixed(5)}）`,
  useCurrent: "現在地",
  pickOnMap: "地図で選ぶ",
  pickCancel: "選ぶのをやめる",
  pickPrompt: { from: "地図をタップして出発地を選んでください", to: "地図をタップして目的地を選んでください" },
  searchLabel: { from: "出発地を住所・駅・施設・地名で検索", to: "目的地を住所・駅・施設・地名で検索" },
  searchPlaceholder: "例: 藤沢駅、藤沢市鵠沼海岸3-5",
  searchButton: "検索",
  searchNote: "検索はこの端末の中で行います。探せるのは、住所（「〇〇町△丁目□番」まで。番の位置は街区の代表点で、号までは分かりません。番まであるのは都市計画区域の中だけです）、駅、バス停、学校・病院・公園などの主な施設、町丁目・大字・地区、名前の付いた信号交差点です。すべてが入っているとは限りません。検索語も現在地の座標も送りません。データの配信元（Cloudflare）には、読んだ区画のファイル名と、番まで探したときはその市区町村のファイル名が届きます（地図の画像は国土地理院から読み込みます）。",
  searching: "検索しています…",
  searchNone: "見つかりませんでした。住所は「藤沢市鵠沼海岸3-5」のように、市区町村名から書くと見つかりやすくなります。駅や施設は名前の一部でも探せます。",
  searchLoadFailed: "検索用のデータを読み込めませんでした。通信の状態を確かめて、もう一度検索してください。",
  searchDataBroken: "検索用のデータが壊れているか、このアプリの版と合いません。ページを読み込み直してください。",
  searchResults: (n, more) =>
    more
      ? `候補が多いため、はじめの${n}件だけ出しています。市区町村名を前に付けると絞り込めます（例: 藤沢市 羽鳥）。`
      : `${n}件見つかりました。選んでください。`,
  // 候補の 1 行: 名前・地域の種類・候補の市区町村
  placeHit: (p) => p.blockMissing
    ? `${p.name}（${p.kind}・${p.muni}。${p.blockMissing}番・番地は見つからないので、町の代表点）`
    : `${p.name}（${p.kind}・${p.muni}）`,
  // 選んだあとに地点として出す名前
  placeLabel: (p) => `${p.muni} ${p.name}`,
  swap: "出発地と目的地を入れ替える",

  findRoute: "もう一度探す",
  finding: "ルートを探しています…",
  // 探すのに時間がかかっているとき（秒は探し始めてから）
  findingElapsed: (s) => `ルートを探しています…（${s}秒）`,
  // 結果の表に重ねる（前の結果が古いことを示す）
  // 狭い画面の地図を 1 本の指でなぞったとき
  needPoints: "出発地と目的地を決めてください。",

  geoUnsupported: "このブラウザでは現在地を使えません。",
  geoDenied: "現在地の利用が許可されていません。ブラウザの設定を確かめてください。",
  geoFailed: "現在地を取得できませんでした。",
  geoLocating: "現在地を調べています…",

  // ルート探しの結果
  snapFailedFrom: (mode) => `出発地の近くに${S.modeBy[mode]}通れる道がありません。`,
  snapFailedTo: (mode) => `目的地の近くに${S.modeBy[mode]}通れる道がありません。`,
  same: "出発地と目的地が同じです。",
  unreachable: "この2点を結ぶ道が見つかりません。",
  // 出発地と目的地のそばの道が、別々の島などにあってつながっていない（手段ごと）
  disconnected: (mode) => `選んだ2点は、${S.modeBy[mode]}行ける道でつながっていません。`,
  outOfArea: {
    from: "出発地のあたりには、道と事故のデータがありません（海の上や日本の外など）。",
    to: "目的地のあたりには、道と事故のデータがありません（海の上や日本の外など）。",
  },
  tooFar: "遠すぎるため探せません。直線で約40 kmまでなら探せます。それより遠いときは、読むデータが多すぎて探せないことがあります（使い方を見てください）。",
  noCategories: "避ける事故の種類が選ばれていません。事故を避けるルートは最短と同じです。",
  noConditions: "時間帯・曜日・天候のどれかが1つも選ばれていません。事故を避けるルートは最短と同じです（件数はすべての事故）。",
  safetyWeakened: (x) => `遠回りが最短の${x}倍を超えないよう、避け方を弱めました。`,
  detourCapped: (x) => `最短の${x}倍以内の遠回りでは事故を避けられないため、最短と同じルートです。上限を大きくすると避けられることがあります。`,
  saferTooFar: "事故を避けるルートは、読むデータが多すぎるため探せませんでした。最短と同じルートを出しています。",
  sameRoute: "事故を避けるルートは最短と同じです。",
  // 地図の上に重ねる結果（ルートごとに 1 行）
  summaryShortest: "最短",
  summarySafer: "避ける",
  summarySame: "最短と同じ",
  summaryShortestLine: "灰色の破線",
  summarySaferLine: "緑の実線",
  summaryRoute: (km, min, n, f) => `${km}・${min}・事故${n}件（死亡${f}）`,
  // 最短との差。分は、上の 2 行に出した分どうしの引き算と合わせる
  summaryDiff: "差",
  summaryDiffText: (a, b) => {
    const min = (s) => Math.max(1, Math.round(s / 60));
    const d = min(b.timeS) - min(a.timeS);
    const n = b.accidentCount - a.accidentCount;
    const time = d > 0 ? `+${d < 60 ? `${d}分` : `${Math.floor(d / 60)}時間${d % 60}分`}` : "+1分未満";
    return `${time}（約${(b.timeS / a.timeS).toFixed(2)}倍）・事故${n > 0 ? `+${n}` : n < 0 ? `−${-n}` : "±0"}件`;
  },
  // 避けるルートの上の注意地点
  spotsHeading: (same, n) => `${same ? "ルート" : "避けるルート"}の注意地点（${n}か所）`,
  spotsHelp: "過去に事故が起きた所を、通る順に並べています。押すと地図がそこへ寄ります。",
  spotsTop: (shown) => `事故の多い${shown}か所を選んで、通る順に並べています。押すと地図がそこへ寄ります。`,
  spotsMore: (rest) => `残りの${rest}か所も出す`,
  spotsNone: "選んだ条件の事故は、このルートの道から約20m以内には記録がありません。",
  spotsCaution: "「歩行者2」などは、その人が関わった事故の件数です（1件を両方に数えることがあります）。一覧に無い所が安全という意味ではありません。",
  spotWhere: (m) => (m < 50 ? "出発してすぐ" : `出発から約${S.km(m)}`),
  spotWhat: (s) => `事故${s.count}件${s.fatal ? `（死亡${s.fatal}）` : ""}`,
  spotKinds: (kinds) => [1, 2, 4].map((b, i) => [S.kindNames[b], kinds[i]]).filter(([, n]) => n).map(([k, n]) => `${k}${n}`).join("、"),

  accidentsNote: "事故の件数は、ルートの道から約20m以内で起きた、選んだ種類・時間帯・曜日・天候の事故です（どれかを1つも選んでいないときはすべての事故）。",
  km: (m) => (m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(1)} km`),
  minutes: (s) => {
    const m = Math.max(1, Math.round(s / 60));
    return m < 60 ? `${m}分` : `${Math.floor(m / 60)}時間${m % 60}分`;
  },

  accidentHeading: "地図に出す事故の地点",
  accidentZoomHint: "事故の地点は、地図を拡大すると出ます（さらに拡大してください）。",
  injuryZoomHint: "いまの広さでは死亡事故だけを出しています。負傷事故は、さらに拡大すると出ます。",
  accidentLoading: "事故の地点を読み込んでいます…",
  accidentTooWide: "表示している範囲が広すぎます。地図を拡大してください。",
  accidentLegendFatal: "死亡事故",
  accidentLegendInjury: "負傷事故",
  // 治安の参考（窃盗 7 手口）
  crimeLabel: "治安の参考（窃盗7手口の町ごとの件数）を地図に出す",
  crimeKinds: ["ひったくり", "車上ねらい", "部品ねらい", "自動販売機ねらい", "自動車盗", "オートバイ盗", "自転車盗"],
  crimeLegendTitle: ([a, b]) => (a === b ? `${a}年に警察が認知した件数（1 km²あたり）` : `1年間に警察が認知した件数（1 km²あたり。都道府県により${a}〜${b}年）`),
  crimeBand: (from, to) => (from === null ? `${to}件未満` : to === null ? `${from}件以上` : `${from}〜${to}件`),
  crimeNoDataLegend: "データなし",
  crimeNote: (few) => `塗っていない町は0件です。${few}件以下の町は、いちばん薄い色にしています。人や自転車の多い駅前などで多くなる数で、町の安全・危険の判定ではありません。ルートの計算には使っていません。地図を押すと、その町の内訳が出ます。`,
  crimeLoading: "窃盗の件数を読み込んでいます…",
  crimeZoomHint: "町の色は、地図を拡大すると出ます（さらに拡大してください）。",
  crimeFailed: "窃盗の件数を読み込めませんでした。通信の状態を確かめて、チェックを入れ直してください。",
  crimeTown: (t) => `${t.city}${t.name || "（町の名前なし）"}`,
  crimeTotal: (year, n) => `窃盗7手口: ${n}件（${year}年）`,
  crimeDensity: (d) => `1 km²あたり約${d < 10 ? Math.round(d * 10) / 10 : Math.round(d)}件`,
  crimeBreakdown: (parts) => parts.map(([name, n]) => `${name}${n}`).join("・"),
  crimeUnplaced: (city, n) => `${city}には、ほかに町を特定できない件数が${n}件あります。`,
  crimeUnpublished: (pref, names) => `${pref}は、${names.map((x) => `「${x}」`).join("")}のデータを確認できないため、数に入っていません。`,
  crimeNoData: (pref, year) => `${pref}は、${year}年のデータがありません（0件という意味ではありません）。`,
  crimeNowhere: "ここは、町の境界のデータの外です。",
  crimePoint: { from: "出発地", to: "目的地" },
  yearMonth: (yyyymm) => `${Math.floor(yyyymm / 100)}年${yyyymm % 100}月`,
  severity: { 1: "死亡事故", 2: "負傷事故" },
  kindNames: { 1: "歩行者", 2: "自転車", 4: "車・バイク" },
  kinds: (names) => `関わった人: ${names.join("、")}`,
  kindsNone: "種類不明",
  // 事故の点の吹き出し
  hourOf: (h) => (h >= 0 && h < 24 ? `${h}時台` : ""),
  // 例: 金曜、金曜・祝日（d は accDay）
  dayOf: (d) => [1, 2, 4, 8, 16, 32, 64].filter((b) => d & b).map((b) => `${S.dayNames[b]}曜`)
    .concat(d & 128 ? [S.dayNames[128]] : []).join("・"),
  condOf: (cond) => Object.keys(S.condNames).filter((b) => cond & b).map((b) => S.condNames[b]).join("・"),
  popupType: (t) => `事故の種類: ${t}`,
  popupMore: "詳しく見る",
  // 事故の詳しい内容（警察庁の本票・補充票・高速票）
  detailTitle: "事故の詳しい内容",
  detailLoading: "読み込んでいます…",
  detailFailed: "詳しい内容を読み込めませんでした。通信の状態を確かめて、もう一度押してください。",
  detailMissing: "この事故の詳しい内容は見つかりませんでした。",
  detailSummary: (d) => [d.type && `事故の種類: ${d.type}`, d.daynight && `昼夜: ${d.daynight}`, d.weather && `天候: ${d.weather}`]
    .filter(Boolean).join("／"),
  sectionMain: "事故（本票）",
  sectionSupp: (i) => `ほかの関係者 ${i}人目（補充票）`,
  sectionHwy: "高速道路（高速票）",
  detailEmpty: "（空欄）",
  detailNoCode: (v) => `${v}（コード表に無い値）`,
  detailNote: "出典: 警察庁「交通事故統計情報のオープンデータ」の本票・補充票・高速票。コードは警察庁のコード表で言葉に直しています（2019〜2021年の記録も2022年以降のコード表で読み、その年にだけある項目は2021年のコード表によります）。コード表の無い項目（番号・日時・緯度経度など）は値のままです。",
  detailClose: "閉じる",

  markerFrom: "出発",
  markerTo: "目的",

  loadingData: "データを確かめています…",
  dataLoadFailed: "データを読み込めませんでした。通信の状態を確かめて、ページを読み込み直してください。通信の無い所では、前に使った範囲だけ探せます。",
  dataFormatUnsupported: "データの形式がこのアプリの版と合いません。ページを読み込み直してください。ルートは探せません。",
  dataCorrupt: "データが壊れているため読み込めませんでした。ルートは探せません。",
  unexpectedError: "思わぬエラーが起きました。ページを読み込み直してください。続くときは、ブラウザのコンソールの内容を添えて知らせてください。",
  closeError: "閉じる",
  updateReady: "新しい版の用意ができました。更新すると、いまの出発地・目的地は消えます。",
  updateApply: "更新する",
  updateApplying: "更新しています…",
  settingsNotSaved: "設定をこのブラウザに保存できませんでした（次回は既定に戻ります）。",

  attrGsi: '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank" rel="noopener">地理院タイル</a>',
  attrOsm: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>（ODbL）',
  attrNpa: "出典：警察庁ウェブサイト（交通事故統計情報のオープンデータ）を加工して作成（公共データ利用規約 PDL1.0）",
  attrIsj: '<a href="https://nlftp.mlit.go.jp/isj/" target="_blank" rel="noopener">「位置参照情報ダウンロードサービス」（国土交通省）</a>を加工して作成（住所の検索）',
  attrCrime: '都道府県警察「犯罪オープンデータ」、<a href="https://www.e-stat.go.jp/" target="_blank" rel="noopener">「令和2年国勢調査 町丁・字等別境界データ」（総務省統計局）</a>を加工して作成（治安の参考。<a href="help.html#crime-sources">都道府県ごとの取得元</a>）',
  attrLeaflet: '<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>（BSD-2-Clause）',
  sourcesHeading: "出典",
  versionLabel: (v) => `版 ${v}`,
  mapLabel: "地図",

  aboutOpen: "このアプリについて",
  aboutTitle: "このアプリについて",
  aboutClose: "閉じる",
  helpLink: "使い方と説明",
  aboutHelp: "使い方・計算方法・プライバシーポリシー",
  feedbackHeading: "ご意見・不具合の報告",
  feedbackX: "X（旧Twitter）のダイレクトメッセージ: @uchidakoichi",
  feedbackGitHub: "GitHub の Issues（uchidakoichi/SafeRoute）",
  aboutChangelog: "更新履歴",
  changelogFailed: "更新履歴を読み込めませんでした。",
  aboutVersion: "版",
  aboutDataYears: "事故データの期間",
  aboutYears: (y) => `${y[0]}年〜${y[1]}年`,
  aboutBuiltAt: "データの作成日",
  aboutOsm: "道路データ（OpenStreetMap）の時点",
  aboutGeo: "現在地の利用",
  aboutOffline: "読んだデータを端末に残す",
  offlineStatus: { on: "使っています", off: "まだ使っていません（次に開いたときから使います）", unsupported: "このブラウザでは使えません" },
  aboutDataUnknown: "データを読み込めていません",
  geoStatus: {
    unsupported: "このブラウザでは使えません",
    granted: "使えます（許可済み）",
    denied: "許可されていません（ブラウザの設定で変えられます）",
    prompt: "使えます（使うときにブラウザが許可を尋ねます）",
    available: "使えます（許可の状態は確認できません）",
  },
  aboutNpaProcessed: "このアプリは、警察庁の交通事故統計情報のオープンデータを加工して作っています（事故の地点を道に結び付け、件数を数えています）。",
  aboutOsmLicense: "道路と地名（検索に使う町丁目・交差点の名前）のデータは OpenStreetMap のデータベース（ODbL）から取り出して加工しています。",
};

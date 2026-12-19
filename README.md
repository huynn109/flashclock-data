# Dữ liệu của Flash Clock

Kho dữ liệu tĩnh của app Flash Clock: những tệp đổi thường hơn app, đăng bằng GitHub Pages để app tải bản mới mà
không cần ra bản app mới. Kho này công khai: không đưa khoá, mật khẩu hay thông tin cá nhân vào bất kỳ tệp nào.

## Có gì

| Tệp | Là gì |
|---|---|
| `v1/index.json` | Danh mục: `schema` (app đọc được `1`) và `version` của từng tệp |
| `v1/places.json` | Các sàn: trang để đo giờ của sàn, tên miền, mẫu nhận dạng link, mã chiến dịch affiliate |
| `v1/library.json` | Thư viện link: các link có sẵn của từng sàn |
| `v1/drops.json` | Lịch thả mã: các khung giờ thường lệ |
| `v1/codes-shopee.json`, `v1/codes-tiki.json` | Mã đang có: mã giảm giá của shop, tác vụ ghi lại vài lần một ngày |
| `check.py` | Kiểm tra các tệp theo đúng luật app dùng khi nhận tệp |
| `codes/` | Tác vụ lấy mã: `fetch_codes.py`, `config.json`, `fresh.py` (bước dừng sớm), và test của chúng |
| `.github/workflows/codes.yml` | Lịch chạy tác vụ: một khung mỗi 15 phút, nhưng GitHub chỉ chạy vài khung một ngày |

Bản đi kèm app nằm trong kho của app, ở `core/links/src/commonMain/composeResources/files`. Các tệp catalog trùng với `v1`; tệp mã đi kèm
app luôn rỗng (app không mang mã thật: mã hết hạn sau vài ngày).

## Sửa một tệp

1. Sửa tệp, rồi tăng `"version"` trong tệp đó lên 1.
2. Ghi đúng số đó vào `v1/index.json`.
3. Chạy `python3 check.py`. Chỉ đăng khi nó báo `all good`.

App chỉ tải tệp có `version` lớn hơn bản nó đang có. Cấu trúc tệp đổi theo kiểu app cũ không đọc được thì làm thư mục
`v2` với `schema` mới, kèm một bản app biết đọc nó; app cũ vẫn đọc `v1`.

Tệp mã không sửa tay: tác vụ ghi lại chúng và tự tăng version.

## App tải thế nào

- Địa chỉ gốc là hằng `DATA_BASE_URL` trong
  `core/links/src/commonMain/kotlin/com/acme/flashclock/core/links/DataFiles.kt`:
  `https://flashclock-data.tapglot.com/v1`, thư mục `v1` của trang GitHub Pages của kho này dưới tên miền riêng, không
  có `/` ở cuối. Pages phát từ nhánh `main` (thư mục gốc), và tệp `CNAME` ở gốc kho giữ tên miền đó: xoá tệp là trang
  mất tên miền. Bản app đã phát hành giữ địa chỉ này mãi và không theo chuyển hướng, nên tên miền phải luôn trỏ về trang
  này. App chỉ hỏi qua https.
- Các tệp catalog: mỗi lần app mở (`AppStartup`), tối đa 12 giờ một lần. Tệp mã: mỗi lần mở màn Mã đang có, tối đa
  một giờ một lần (khoá riêng `data.codes.checkedAt`). Mỗi lần: tải `index.json`; với mỗi tệp có `version` lớn hơn cả
  bản đi kèm lẫn bản đã giữ thì tải tệp, kiểm tra (`DataCheck.kt`, cùng luật với `check.py`), version trong tệp phải
  khớp index, rồi giữ trên máy (multiplatform-settings, khoá `data.text.<tên tệp>` và `data.version.<tên tệp>`).
- Tệp không tải được, quá 512 KB, sai luật hay lệch version thì bỏ qua: app giữ bản đã có, hoặc dùng bản đi kèm.
- Lần đọc sau (`CatalogRepository`, `CodeRepository`) lấy bản mới hơn trong hai bản: bản đã giữ và bản đi kèm.
- Chỉ HTTPS.

## Luật link

Mỗi link trong tệp (link của Thư viện link, link của mỗi mã) phải mở trên một tên miền của sàn đó (`domains` trong
`places.json`) hay một tên miền con của nó. Phần host, từ `https://` tới dấu `/`, `?` hay `#` đầu tiên, chỉ được có
chữ, số, `-` và `.` (hoa thường như nhau). Link có tên người dùng (`…@`), cổng (`:443`), `\`, `%` hay chữ không phải
ASCII ở phần đó bị từ chối, để không trình đọc địa chỉ nào hiểu ra một host khác. Mỗi tên miền trong `domains` phải là
một tên host như `shopee.vn`. App (`DataCheck.kt`) và `check.py` giữ đúng luật này: tệp có một link sai là tệp hỏng.

## Mã giảm giá (Phase 7)

- `codes/fetch_codes.py` gọi API của AccessTrade (`offers_informations`, `merchant=shopee` rồi `tikivn`, `status=1`,
  `limit=50`, từng trang, cách nhau 1,5 giây; gặp 429 thì chờ rồi hỏi lại), đọc mỗi offer thành một mã cho mỗi coupon:
  `id`, `shop` (tên trong `[...]`), `code`, `start`, `end` (chỉ có ngày), `link` (trang shop có mã), và điều mã cho:
  `pct` (phần trăm) với `max` (tối đa), hoặc `cut` (số tiền), cùng `min` (đơn tối thiểu); không đọc được thì giữ nguyên
  câu của shop ở `desc`. `link` giữ đúng như API trả (cả `ref=sansandeals`). Tệp không mang link affiliate: `aff_link`
  của API mở ra trang 404 khi chiến dịch của sàn chưa được duyệt, nên app tự gắn khi người dùng mở, theo đúng luật ở
  "Gắn link affiliate" dưới đây. Tệp cũ còn `wrap` (ở đầu tệp) và `aff` (ở mỗi mã) vẫn hợp lệ: app và `check.py` bỏ qua.
- Mã có `link` sai "Luật link" ở trên bị bỏ trước tiên. Tác vụ in số mã bị bỏ của mỗi sàn, và lượt chạy báo đỏ để có
  người xem lại, nhưng các mã còn lại vẫn được đăng. Đo ngày 2026-12-02: 5.061 mã Shopee và 86 mã Tiki, không mã nào
  bị bỏ (mọi link nằm trên `shopee.vn` và `tiki.vn`).
- Bỏ mã đã hết hạn (theo ngày Việt Nam) và mã trùng `id`, xếp theo ngày hết hạn, sớm nhất trước, giữ tối đa `cap` mã
  mỗi sàn (`codes/config.json`). Lần chạy của một sàn lỗi thì giữ nguyên tệp cũ của sàn đó.
- **Vì sao `cap` là 1.000:** lần chạy thật ngày 2026-12-01 lấy được 3.850 mã Shopee và 101 mã Tiki. Mỗi mã khoảng
  320 byte (gần nửa là link), 1.000 mã Shopee là 323 KB, dưới giới hạn 512 KB mỗi tệp của app, và app giữ tệp trong
  bộ nhớ cài đặt của máy. Trang tĩnh nén khi gửi nên lượt tải nhỏ hơn nhiều. Danh sách xếp theo ngày hết hạn và được
  làm lại vài lần một ngày, nên mã hết hạn sớm đi ra thì mã sau vào. Muốn nhiều hơn thì giảm trường giữ lại trước khi
  tăng `cap`.
- Nguồn mã nằm sau lớp `CodeSource`: thêm mạng khác là thêm một lớp, tệp app đọc giữ nguyên.
- Khoá chỉ đọc từ biến môi trường `ACCESSTRADE_KEY` (secret của kho), không in ra, không ghi vào tệp nào.
- Thử: `python3 -m unittest discover -s codes -p "test_*.py"` (trang mẫu, 429, lỗi thì giữ tệp cũ, lọc, đọc mô tả,
  luật link, khi nào lượt chạy dừng sớm).
- Workflow `codes.yml` có một khung chạy mỗi 15 phút, ở phút 4, 19, 34 và 49, tránh đầu giờ là lúc GitHub bận nhất.
  Bước đầu tiên sau checkout (`codes/fresh.py`) xem lần lấy hay thử mã gần nhất cách đây bao lâu. Nó đọc `updatedAt`
  của các tệp mã (cũng là giờ app ghi ở dòng "Cập nhật") và giờ của commit cuối, nếu commit đó do tác vụ tạo. Chưa tới
  50 phút thì lượt chạy dừng sau vài giây và báo xanh. Nhờ bước này, AccessTrade bị gọi nhiều nhất khoảng mỗi giờ một
  lần dù GitHub chạy bao nhiêu khung; bản thân bước này không gọi mạng và không dùng khoá. Lượt chạy bằng tay (Run
  workflow) thì luôn lấy mã.
- Một lượt lấy mã chạy test, lấy mã, chạy `check.py`, rồi commit thư mục `v1` ("Codes <giờ>"). Một sàn lỗi, hay bỏ mã
  vì link, thì lượt chạy báo đỏ nhưng những gì qua được vẫn được đăng. Lượt không đăng được gì (mọi sàn đều lỗi, hoặc
  tệp không qua `check.py`) vẫn để lại một commit rỗng "Codes tried <giờ>", để các khung sau cũng chờ như sau một lần
  lấy được mã. Bước dừng sớm chỉ tính commit có đúng hai dạng tên này.
- Có người push lên nhánh trong lúc tác vụ đang lấy mã thì lần push của tác vụ bị từ chối; nó kéo commit kia về rồi push
  lại một lần. Vẫn không push được (ví dụ một luật mới của kho chặn bot) thì lượt chạy báo đỏ, không commit nào của tác
  vụ vào kho, và các khung sau lấy mã lại cho tới khi push được: nhiều nhất 4 lần một giờ, khoảng 400 lượt gọi API.
- **Vì sao 15 phút một khung:** GitHub chạy lịch hẹn giờ trễ, có khi bỏ hẳn. Đo từ 2026-12-02 tới 2026-12-09, lịch cũ
  `17 * * * *` (mỗi giờ một lần) chỉ chạy 15 lần trong 8 ngày: ngày đầu không lần nào, sau đó 1 tới 4 lần một ngày,
  mỗi lần trễ tới 58 phút so với khung. Hai lần lấy mã thường cách nhau khoảng 9 giờ, có lần 27 giờ, nên mã trong app
  có lúc cũ hơn một ngày. Mỗi lượt lấy mã mất 5,5 tới 7 phút (đo trên 17 lượt).
- **Lịch 15 phút chạy thật ra sao:** đếm từ 2026-12-10, ngày lịch này vào `main`, tới hết 2026-12-18 (ngày theo UTC),
  GitHub chạy 21 lượt trong 9 ngày, 1 tới 5 lượt một ngày. 5 lượt báo đỏ: một lượt không nối được tới GitHub lúc
  checkout nên không đăng gì; bốn lượt AccessTrade trả lỗi 500 hay 502 cho Shopee, nên tệp Shopee giữ bản cũ còn tệp
  Tiki vẫn được đăng. Tệp Tiki được làm mới 20 lần, mỗi lần cách lần trước từ 3 tới hơn 21 giờ; tệp Shopee 16 lần,
  cách từ 3 tới hơn 52 giờ. Vậy danh sách mã được làm mới vài lần một ngày, có lúc cách nhau hơn nửa ngày.

## Gắn link affiliate (Phase 7)

`places.json` có `affiliate` cho Shopee, Lazada, Tiki (đánh dấu `PHASE7-ID`). Số trong link của AccessTrade là id tài
khoản, giống nhau cho mọi sàn; AccessTrade chọn chiến dịch theo tên miền của link. Vì vậy chỉ điền id cho sàn đã được
duyệt chiến dịch: để trống thì app mở link gốc. Có id thì link sàn người dùng bấm mở (Thư viện link, "Thử mở", nút "Mở"
và "Bắt đầu săn", "Copy mã và mở shop" ở Mã đang có) đi qua `https://go.isclix.com/deep_link/<id>?url=<link>`; mở không
được thì mở link gốc. Không bao giờ gắn ở lần tự mở link đúng giờ và ở nút BẤM NGAY của đồng hồ nổi. Điền id: sửa
`affiliate`, tăng version của `places.json` và index, chạy `check.py`.

## Việc của chủ dự án

1. Thêm secret `ACCESSTRADE_KEY` (khoá AccessTrade) ở Settings › Secrets and variables › Actions. Khoá chỉ nằm ở đó.
2. Khi được duyệt chiến dịch của sàn nào, điền id tài khoản AccessTrade vào `affiliate` của sàn đó trong `places.json`.
3. Mỗi lần đổi dữ liệu tay: sửa, tăng version, chạy `check.py`, rà lại xem có lộ khoá hay thông tin cá nhân không, rồi đăng.

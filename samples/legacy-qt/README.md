# legacy-qt: clang-tidy modernizeの回帰試験用sample

`migration/legacy-qt-modernization.md`の実行手順8（任意cleanup）の件数とfixの確認に使う、古い書き方（`typedef`、`virtual`の上書き、index loop、空のdestructor、`nullptr`でない`0`）を含む小さなQt projectです。期待する件数（`sort -u`後）は合計8件で、内訳は`modernize-use-nullptr` 3、`modernize-use-override` 2、`modernize-use-using` 1、`modernize-use-equals-default` 1、`modernize-loop-convert` 1です（clang-tidy 23.1.3、2026-10-16）。`scripts/regression/run.sh modernize`が確かめます。

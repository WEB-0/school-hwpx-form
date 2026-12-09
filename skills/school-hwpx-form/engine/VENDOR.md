# engine/ — 함께 넣은 python-hwpx

이 폴더는 [python-hwpx](https://github.com/airmang/python-hwpx)(Apache-2.0)를 **고치지 않고** 넣은 것이다.
스킬이 인터넷 없이도 돌아가야 해서 `pip install` 대신 함께 넣었다.

| 항목 | 값 |
|---|---|
| 이름·버전 | python-hwpx 7.3.0 |
| 받은 곳 | PyPI 공식 wheel `python_hwpx-7.3.0-py3-none-any.whl` |
| wheel sha256 | `fa2b9691430483e212993952e0a37286939fbac6bcb7d6c29445e4bcf4d55163` |
| 넣은 것 | wheel 안의 `hwpx/` 전체, `python_hwpx-7.3.0.dist-info/`의 `METADATA`와 `licenses/` |
| 뺀 것 | `dist-info`의 `RECORD`, `WHEEL`, `entry_points.txt`, `top_level.txt`(설치용 파일) |
| 필요한 것 | Python 3.10 이상, `lxml`(4.9 이상 7 미만) |

경량판(`school-hwpx-form-lite.zip`)에서는 위의 파일들이 `python-hwpx.zip` 하나로 묶여 있다(내용은 같다).
도구가 필요할 때 임시 폴더에 풀어 쓰고, 끝나면 지운다. 라이선스 전문은 묶음 밖에도 그대로 둔다.

쓰는 곳(`scripts/hwpx_form.py`)
- `convert`: `.hwp → .hwpx` 변환(`HwpxDocument.open` → `save`)
- `fill`·`check`·`many`: 결과 파일 열기 시험과 규격 검사
  (`hwpx.tools.package_validator.validate_editor_open_safety`, `hwpx.tools.id_integrity.check_id_integrity`)

새 버전으로 바꾸기(저장소에서):

```bash
python tools/update_engine.py 7.3.0
```

그다음 `python -m unittest discover -s tests`로 시험을 돌린다. 이 파일의 버전·해시는 도구가 다시 쓴다.

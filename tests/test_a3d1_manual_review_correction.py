import pandas as pd
import pytest

from src.pre_processing.A_3d2_outlier_correction import A3D_FILENAME_TEMPLATE
from src.pre_processing.A_3d1_manual_review_correction import (
    _load_manual_reviews,
    apply_manual_reviews_to_a3d,
    apply_manual_reviews_to_df,
    default_review_csv_for_chapter,
    ensure_review_csv_exists,
    REVIEW_CSV_HEADER,
)
import src.pre_processing.A_3d1_manual_review_correction as a3d1_module


def _write_review_csv(path, rows):
    columns = [
        "exp_iso3",
        "imp_iso3",
        "k",
        "year",
        "hs_chapter",
        "category",
        "q",
        "v",
        "source_exp_region",
        "source_imp_region",
        "source_region_type",
        "q_manual",
        "v_manual",
        "reviewer",
        "review_date",
        "review_notes",
    ]
    df = pd.DataFrame(rows)
    for col in columns:
        if col not in df.columns:
            df[col] = pd.NA
    df = df[columns]
    # append fully-blank trailing rows, mirroring the real spreadsheet-exported CSV
    blank = pd.DataFrame([{c: pd.NA for c in columns}] * 3)
    pd.concat([df, blank], ignore_index=True).to_csv(path, index=False)


def _write_a3d(a3d_dir, hs_chapter, year, rows):
    a3d_dir.mkdir(exist_ok=True)
    pd.DataFrame(rows).to_parquet(
        a3d_dir / A3D_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter, year=year),
        index=False,
        engine="pyarrow",
    )


class TestLoadManualReviews:
    def test_blank_trailing_rows_are_dropped(self, tmp_path):
        csv_path = tmp_path / "reviews.csv"
        _write_review_csv(
            csv_path,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720711,
                    "year": 2013,
                    "hs_chapter": 72,
                    "q_manual": 100.0,
                    "v_manual": 50.0,
                }
            ],
        )
        out = _load_manual_reviews(csv_path)
        assert len(out) == 1

    def test_row_with_neither_manual_value_is_dropped(self, tmp_path):
        csv_path = tmp_path / "reviews.csv"
        _write_review_csv(
            csv_path,
            [{"exp_iso3": "CAN", "imp_iso3": "EGY", "k": 720711, "year": 2013, "hs_chapter": 72}],
        )
        out = _load_manual_reviews(csv_path)
        assert out.empty

    def test_missing_file_returns_empty(self, tmp_path):
        out = _load_manual_reviews(tmp_path / "does_not_exist.csv")
        assert out.empty


class TestApplyManualReviewsToA3d:
    def test_matching_row_is_overwritten(self, tmp_path):
        input_dir = tmp_path / "A_3d_merged_trade"
        output_dir = tmp_path / "A_3d1_manually_corrected_trade"
        csv_path = tmp_path / "reviews.csv"

        _write_a3d(
            input_dir,
            72,
            2013,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "q": 20731458.472,
                    "v": 30041.073,
                    "year": 2013,
                }
            ],
        )
        _write_review_csv(
            csv_path,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "year": 2013,
                    "hs_chapter": 72,
                    "q_manual": 20731.5,
                    "v_manual": 30041.073,
                }
            ],
        )

        result = apply_manual_reviews_to_a3d(
            input_dir, output_dir, review_csv_path=csv_path, hs_chapters=[72], years=[2013]
        )

        assert result["n_manual_corrections_applied"] == 1
        out_df = pd.read_parquet(
            output_dir / A3D_FILENAME_TEMPLATE.format(hs_chapter=72, year=2013), engine="pyarrow"
        )
        row = out_df.iloc[0]
        assert row["q"] == pytest.approx(20731.5)
        assert row["v"] == pytest.approx(30041.073)

    def test_non_matching_rows_are_untouched(self, tmp_path):
        input_dir = tmp_path / "A_3d_merged_trade"
        output_dir = tmp_path / "A_3d1_manually_corrected_trade"
        csv_path = tmp_path / "reviews.csv"

        _write_a3d(
            input_dir,
            72,
            2013,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "q": 20731458.472,
                    "v": 30041.073,
                    "year": 2013,
                },
                {
                    "exp_iso3": "FRA",
                    "imp_iso3": "JPN",
                    "k": 720711,
                    "q": 50.0,
                    "v": 50.0,
                    "year": 2013,
                },
            ],
        )
        _write_review_csv(
            csv_path,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "year": 2013,
                    "hs_chapter": 72,
                    "q_manual": 20731.5,
                    "v_manual": 30041.073,
                }
            ],
        )

        apply_manual_reviews_to_a3d(
            input_dir, output_dir, review_csv_path=csv_path, hs_chapters=[72], years=[2013]
        )

        out_df = pd.read_parquet(
            output_dir / A3D_FILENAME_TEMPLATE.format(hs_chapter=72, year=2013), engine="pyarrow"
        )
        untouched = out_df[out_df["exp_iso3"] == "FRA"].iloc[0]
        assert untouched["q"] == 50.0
        assert untouched["v"] == 50.0

    def test_unmatched_review_row_applies_nothing_and_does_not_crash(self, tmp_path, capsys):
        input_dir = tmp_path / "A_3d_merged_trade"
        output_dir = tmp_path / "A_3d1_manually_corrected_trade"
        csv_path = tmp_path / "reviews.csv"

        _write_a3d(
            input_dir,
            72,
            2013,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "q": 100.0,
                    "v": 100.0,
                    "year": 2013,
                }
            ],
        )
        # key doesn't match any row in the A_3d file (wrong HS6 code)
        _write_review_csv(
            csv_path,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 999999,
                    "year": 2013,
                    "hs_chapter": 72,
                    "q_manual": 1.0,
                    "v_manual": 1.0,
                }
            ],
        )

        result = apply_manual_reviews_to_a3d(
            input_dir, output_dir, review_csv_path=csv_path, hs_chapters=[72], years=[2013]
        )

        assert result["n_manual_corrections_applied"] == 0
        out_df = pd.read_parquet(
            output_dir / A3D_FILENAME_TEMPLATE.format(hs_chapter=72, year=2013), engine="pyarrow"
        )
        assert out_df.iloc[0]["q"] == 100.0
        assert "matched no A_3d row" in capsys.readouterr().out

    def test_review_row_only_applies_to_its_own_hs_chapter(self, tmp_path):
        input_dir = tmp_path / "A_3d_merged_trade"
        output_dir = tmp_path / "A_3d1_manually_corrected_trade"
        csv_path = tmp_path / "reviews.csv"

        # same exp/imp/k/year key present in both an HS72 and an HS26 file
        _write_a3d(
            input_dir,
            72,
            2013,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "q": 100.0,
                    "v": 100.0,
                    "year": 2013,
                }
            ],
        )
        _write_a3d(
            input_dir,
            26,
            2013,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "q": 200.0,
                    "v": 200.0,
                    "year": 2013,
                }
            ],
        )
        _write_review_csv(
            csv_path,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "year": 2013,
                    "hs_chapter": 72,
                    "q_manual": 999.0,
                    "v_manual": 999.0,
                }
            ],
        )

        apply_manual_reviews_to_a3d(
            input_dir, output_dir, review_csv_path=csv_path, hs_chapters=[26, 72], years=[2013]
        )

        hs72_out = pd.read_parquet(
            output_dir / A3D_FILENAME_TEMPLATE.format(hs_chapter=72, year=2013), engine="pyarrow"
        )
        hs26_out = pd.read_parquet(
            output_dir / A3D_FILENAME_TEMPLATE.format(hs_chapter=26, year=2013), engine="pyarrow"
        )
        assert hs72_out.iloc[0]["q"] == pytest.approx(999.0)
        assert hs26_out.iloc[0]["q"] == pytest.approx(200.0)

    def test_missing_a3d_file_is_skipped(self, tmp_path):
        input_dir = tmp_path / "A_3d_merged_trade"
        input_dir.mkdir()
        output_dir = tmp_path / "A_3d1_manually_corrected_trade"
        csv_path = tmp_path / "reviews.csv"
        _write_review_csv(csv_path, [])

        result = apply_manual_reviews_to_a3d(
            input_dir, output_dir, review_csv_path=csv_path, hs_chapters=[72], years=[2013]
        )

        assert result["corrected_files"] == []
        assert result["n_manual_corrections_applied"] == 0


class TestEnsureReviewCsvExists:
    def test_creates_header_only_file_when_missing(self, tmp_path, monkeypatch):
        monkeypatch.setattr(a3d1_module, "REVIEW_CSV_DIR", tmp_path)

        created = ensure_review_csv_exists(43)

        assert created is True
        out_path = default_review_csv_for_chapter(43)
        assert out_path.exists()
        df = pd.read_csv(out_path)
        assert list(df.columns) == REVIEW_CSV_HEADER
        assert df.empty

    def test_is_a_noop_when_file_already_exists(self, tmp_path, monkeypatch):
        monkeypatch.setattr(a3d1_module, "REVIEW_CSV_DIR", tmp_path)
        out_path = default_review_csv_for_chapter(72)
        _write_review_csv(
            out_path,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "year": 2013,
                    "hs_chapter": 72,
                    "q_manual": 1.0,
                    "v_manual": 1.0,
                }
            ],
        )
        original_contents = out_path.read_text()

        created = ensure_review_csv_exists(72)

        assert created is False
        assert out_path.read_text() == original_contents

    def test_second_call_after_first_creation_is_a_noop(self, tmp_path, monkeypatch):
        monkeypatch.setattr(a3d1_module, "REVIEW_CSV_DIR", tmp_path)

        assert ensure_review_csv_exists(26) is True
        assert ensure_review_csv_exists(26) is False


class TestApplyManualReviewsToDf:
    """In-memory counterpart to TestApplyManualReviewsToA3d -- no files written for A_3d,
    used by A_3d2_cross_country_correction.correct_outliers_for_hs_chapter to fold manual
    overrides into the same pass as automated correction."""

    def test_matching_row_is_overwritten(self, tmp_path):
        csv_path = tmp_path / "reviews.csv"
        _write_review_csv(
            csv_path,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "year": 2013,
                    "hs_chapter": 72,
                    "q_manual": 20731.5,
                    "v_manual": 30041.073,
                }
            ],
        )
        df_hist = pd.DataFrame(
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "q": 20731458.472,
                    "v": 30041.073,
                    "year": 2013,
                }
            ]
        )

        out_df, n_applied = apply_manual_reviews_to_df(
            df_hist, review_csv_path=csv_path, hs_chapter=72
        )

        assert n_applied == 1
        assert out_df.iloc[0]["q"] == pytest.approx(20731.5)
        assert out_df.iloc[0]["v"] == pytest.approx(30041.073)

    def test_non_matching_rows_untouched(self, tmp_path):
        csv_path = tmp_path / "reviews.csv"
        _write_review_csv(
            csv_path,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "year": 2013,
                    "hs_chapter": 72,
                    "q_manual": 999.0,
                    "v_manual": 999.0,
                }
            ],
        )
        df_hist = pd.DataFrame(
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "q": 100.0,
                    "v": 100.0,
                    "year": 2013,
                },
                {
                    "exp_iso3": "FRA",
                    "imp_iso3": "JPN",
                    "k": 720711,
                    "q": 50.0,
                    "v": 50.0,
                    "year": 2013,
                },
            ]
        )

        out_df, n_applied = apply_manual_reviews_to_df(
            df_hist, review_csv_path=csv_path, hs_chapter=72
        )

        assert n_applied == 1
        untouched = out_df[out_df["exp_iso3"] == "FRA"].iloc[0]
        assert untouched["q"] == 50.0
        assert untouched["v"] == 50.0

    def test_review_row_only_applies_to_its_own_hs_chapter(self, tmp_path):
        csv_path = tmp_path / "reviews.csv"
        _write_review_csv(
            csv_path,
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "year": 2013,
                    "hs_chapter": 72,
                    "q_manual": 999.0,
                    "v_manual": 999.0,
                }
            ],
        )
        # same exp/imp/k/year key, but we're scanning HS26 -- the HS72-tagged review
        # row must not apply
        df_hist = pd.DataFrame(
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "q": 200.0,
                    "v": 200.0,
                    "year": 2013,
                }
            ]
        )

        out_df, n_applied = apply_manual_reviews_to_df(
            df_hist, review_csv_path=csv_path, hs_chapter=26
        )

        assert n_applied == 0
        assert out_df.iloc[0]["q"] == 200.0

    def test_default_review_csv_uses_per_chapter_path(self, tmp_path, monkeypatch):
        monkeypatch.setattr(a3d1_module, "REVIEW_CSV_DIR", tmp_path)
        _write_review_csv(
            default_review_csv_for_chapter(72),
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "year": 2013,
                    "hs_chapter": 72,
                    "q_manual": 1.0,
                    "v_manual": 1.0,
                }
            ],
        )
        df_hist = pd.DataFrame(
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "q": 100.0,
                    "v": 100.0,
                    "year": 2013,
                }
            ]
        )

        out_df, n_applied = apply_manual_reviews_to_df(df_hist, hs_chapter=72)

        assert n_applied == 1
        assert out_df.iloc[0]["q"] == pytest.approx(1.0)

    def test_no_reviews_returns_df_unchanged(self, tmp_path):
        csv_path = tmp_path / "empty.csv"
        _write_review_csv(csv_path, [])
        df_hist = pd.DataFrame(
            [
                {
                    "exp_iso3": "CAN",
                    "imp_iso3": "EGY",
                    "k": 720719,
                    "q": 100.0,
                    "v": 100.0,
                    "year": 2013,
                }
            ]
        )

        out_df, n_applied = apply_manual_reviews_to_df(
            df_hist, review_csv_path=csv_path, hs_chapter=72
        )

        assert n_applied == 0
        pd.testing.assert_frame_equal(out_df.reset_index(drop=True), df_hist.reset_index(drop=True))

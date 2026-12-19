"""Application messages. Callers select the language for each view, never for a model."""
from collections.abc import Iterable
import json
import re
from threading import RLock
from time import perf_counter
import unicodedata

from app_paths import resource_path


LANGUAGES = {
    "zh_CN": "简体中文",
    "en_US": "English",
    "zh_TW": "繁體中文",
    "ja_JP": "日本語",
    "es_ES": "Español",
    "de_DE": "Deutsch",
    "fr_FR": "Français",
    "pt_BR": "Português (Brasil)",
    "ko_KR": "한국어",
    "ru_RU": "Русский",
}

# A fixed schema also catches a key missing from every file, including the first.
_KEYS = frozenset("""
    curve_engine curve_optimized curve_fallback curve_calls curve_alignment curve_score
    curve_help curve_fe_help
    hint_settings hint_title hint_explain hint_enabled hint_editor hint_navigation hint_run
    hint_report hint_plot hint_points hint_child hint_ok hint_cancel
    settings save_all session_history memory variables_table definition code_back
    code_fold reveal_file no_definition no_fold manual manual_error
    graph_tools graph_columns graph_legend result_roots no_start_value session_saving
    statement_not_ready
    analysis_tabs analysis_restore analysis_restore_help analysis_edit_help analysis_confidence_help
    parameter_sensitivity profile_sampling profile_center profile_figures
    profile_lower profile_upper profile_samples profile_plots
    profile_all_plots profile_penalty profile_penalty_on profile_penalty_off
    profile_method_css profile_method_partial profile_method_morris profile_method_sobol
    profile_method_salibmorris profile_trajectories profile_morris_help
    profile_method_scipysobol profile_sampling_continuous profile_sampling_quantized profile_ready
    profile_hint profile_ineligible profile_invalid_center profile_invalid_range
    profile_invalid_samples profile_method_help profile_sampling_help profile_range_help
    profile_samples_help profile_center_help profile_figures_help profile_penalty_help
    statement_execute statement_result profile_partial
    grid_low grid_high grid_count grid_help grid_error grid_manual sens_response
    sens_metric sens_normal sens_absolute sens_all sens_tip sens_scale sens_units sens_zero sens_scroll
    mp_generate mp_debug mp_draft mp_fill
    pred_brief pred_full pred_complete pred_fold pred_file pred_once
    pred_step pred_inputs pred_targets pred_free pred_fixed pred_unused
    pred_trust pred_static pred_apply pred_nochange pred_fence pred_estimate
    pred_direct pred_slots pred_overlap
    blocks find_block nav_help previous_block next_block needs_input reference_note scan_values scan_info
    method_scout method_once method_lattice method_milp why_lattice why_milp why_scout why_once
    invalid_points numeric_rejections_prefix numeric_rejections_suffix numeric_first_error
    method_fallback_algorithm method_fallback_reason method_fallback_selected method_direct
    search_box first_only
    mip_nodes mip_bound mip_gap mip_time
    sample_book contest_book contest_title contest_hint concise_book
    index_keywords index_functions index_operators index_back index_hint
    derived_values
    bound_table
    update_menu update_ask update_latest update_checking update_downloading update_failed
    update_cancelled update_wait
    parts_title parts_core parts_absent parts_changed parts_current parts_get parts_total parts_tip parts_pysr parts_aifeynman parts_python parts_missing
    license_register license_refresh license_trial license_expired license_vip license_unavailable
    vip_inactive open_script_folder script_folder_error result_table_page result_table_data
    E061
    overwrite_result output_exists output_filename output_path
    method_adaptive generation_count reached_target sheet_edits grid_pending
    save_result folder_failed grid_find grid_clear grid_all grid_sort_up
    grid_sort_down grid_row grid_column grid_tip grid_apply grid_arrow
    stale_child why_adaptive adaptive_rounds adaptive_goal
    observed_table aligned_table trajectory_table table_in_fit
    global_search local_polish polish_skipped
    quick_population quick_members quick_fallback
    quick_sample quick_local quick_initial_loss quick_refit quick_inherit quick_original
    selection_stats selection_excluded selection_predicted selection_role
    table_data sheet_kind sheet_input search_find search_replace search_previous
    search_next search_replace_one search_replace_all search_case search_close search_none
    search_replaced search_hint search_replace_hint archive_title archive_named archive_edited
    observation_count regression_df residual_se f_statistic f_probability mape_count
    method_trf_scaled why_trf_scaled
    edit_menu solve_menu outputs_menu exit_app open_suite set_startup
    startup cut paste select_all formula_preview formula_as
    go_previous go_next complete_keyword complete_function switch_examples link_table
    data_help restart_model copy_roots copy_unique mode_menu axis_ticks
    home back_view forward_view pan_view zoom_box select_box
    grid_lines drag_legend reset_legend source_axis clear_points copy_subset
    copy_points save_figure copy_figure help_topic guide examples_book
    api_help view_roots plot_tip cursor_line cursor_col select_formula
    start_save_first start_configured start_missing multi_example all_table_total stats_metrics
    loss_value loss_function weighted_sse_out score_bias score_max score_adj
    score_dof scale_factor output_fit_rows output_formula model_text table_number
    source_row no_fit_metric base_dir_missing invalid_plot_spec metric_invalid
    plot_mode_point_point plot_mode_point_line plot_mode_line_line plot_mode_xy plot_mode_residual plot_scale_auto
    plot_scale_linear plot_scale_ln plot_scale_log10 plot_default_y plot_default_series plot_row_number
    plot_series plot_panel plot_x_axis plot_y_axis plot_active plot_trace
    plot_objective plot_no_data plot_invalid_scale plot_invalid_column plot_unavailable_mode plot_select_data
    plot_image_error plot_clipboard_error plot_export_limit
    new open save save_as sample check run stop export copy language editor preview results
    plot data clear summary residuals parameters task algorithm budget model fit minimize
    maximize solve feasible calculate observed predicted residual row variable value target
    violations loss rmse evaluations status ready running cancelled completed failed limit
    max_iterations budget_exhausted user_stopped cma_convergence cma_restart_limit
    stagnation schedule_complete no_finite_value fixed_bounds finite_domain_exhausted
    stale no_result confirm_first confirm_changes saved loaded copied not_converged file_error
    invalid_input unsupported cancelled_request example_fit example_minimize example_solve
    example_calculate paste_data undo redo rows columns inferred declared selected all
    inspect_hint copy_summary report yes no unknown all_files error_location no_feasible
    no_root exhaustive converged no_parameters iterations max_fe choose_example data_rows
    formula fit_curve evaluate compute file example examples stop_reason confirm_close
    save_report invalid_model title all_blocks current_block missing_error drop_row
    mask_response missing_data weights seed details stage feasible_yes feasible_no candidates
    value_range initial open_model save_model new_model fit_inputs paste_hint enter_formula
    result_hint select_model plot_unavailable predict format error help
    constraints equations partial residual_target check_again run_to_confirm shortcut_words
    shortcut_functions inline_table backup model_source load_data replace_table history book
    copy_report plot_fit axis_x file_conflict instructions language_changed ready_to_run
    clear_confirm no_suggestions
    choose_sheet sheets import_sheet sheet_values repair_hint insert_multiply symbol simulation
    time states rhs_count rhs_limit analysis_count analysis_limit integral derivative matrix
    complex real_part imaginary_part fit_status sample_ode sample_matrix sample_integral
    sample_derivative sample_weighted predictions confidence_interval extrapolation sensitivity
    not_proven no_certificate solution_count active_rows paste_formula copy_all compare apply
    suggestion sample_permutation sample_polynomial ratio max min residual_sum mean upper lower
    table bounds
    sample_staged sample_drift
    sample_batches sample_refine history_hint file_changed restart_unsupported
    sample_batch_params sample_param_require sample_quantized sample_slice_constraint
    sample_fixed_params
    split_shared split_shared_hint method_mixed_de mixed_de_hint sample_mixed_de remaining_fe
    group_fit group_value group_rows group_fit_hint group_input no_group
    work_area recent_files remember_recent clear_recent remove_recent recent_hint recent_unavailable
    toolboxes toolbox_explain tb_builtin tb_enabled tb_disabled tb_uninstalled tb_install tb_uninstall
    tb_disable tb_enable restore_default load_calibration profile_error recover_profile toolbox_missing
    toolbox_change_hint uninstall_confirm recover_confirm refresh overview_hint experiments
    compare_methods trial_repeat count_repeats each_budget total_budget trial check_plan run_trials
    use_trial experiment_hint methods_hint trial_fe_hint choose_methods choose_trial no_eligible
    trials_hint budget_total_hint result_table table_hint table_scope recorded_at plan_global
    plan_local plan_trf plan_slsqp plan_roots plan_grid plan_mixed plan_stages plan_direct
    plan_fit_warning plan_choices trial_timing recent_open_hint report_data selected_trial
    trial_plan_hint
    tip_new tip_open tip_save tip_save_as tip_wizard tip_analysis tip_language tip_mode tip_examples
    tip_editor tip_import tip_paste tip_missing tip_scope tip_check tip_run tip_stop tip_details
    tip_copy tip_export tip_plot tip_python tip_algorithm tip_python_run tip_python_install tip_bounds
    tip_prediction best_value elapsed solver_status requires_bounds algorithm_conflict
    algorithm_incompatible reset_budget python_trusted python_loaded output_limit working_directory
    time_limit new_script custom_result stop_requested script_changed runtime_check algorithm_name
    use_custom install_package package_list solver_failed_hint osc_result tip_timeout
    auto_method method_osc method_de method_anneal custom_method method_hint bounded_hint low_budget
    method_roots method_grid method_mixed method_profile budget_examples tip_python_source tip_preview
    budget_hint default_budget seed_hint missing_bound local_failed osc_hint sample_osc
    python_workspace python_script run_script run_custom python_warning python_confirm python_output
    python_stop python_package install_tool install_online install_offline install_confirm package_hint
    environment python_missing timeout_seconds python_example algorithm_example custom_hint
    python_truncated python_ready python_packages python_file python_source algorithm_contract
    script_error python_home timed_out invalid_package request_limit custom_invalid trust_code
    algorithm_required python_preset python_clear
    wizard analysis analysis_title slice surface discover validation training complexity
    preview_change editing keep_original apply_change reset close confirm_parameters keywords
    output_column input_column x_axis y_axis x_values y_values point_values analysis_hint
    formula_hint readonly modified no_change conflict direct warm_start source difference
    noisy_fit linear quadratic logarithm reciprocal square_root domain confidence lower_limit
    upper_limit rank dof standard_error not_identifiable use_training only_numeric column
    source_changed unknown_version input_limit field_hint view add delete current method
    run_first use_model no_history export_data
    comment comment_on comment_off insert_params format_code
    comment_none comment_done format_done format_unchanged format_skipped
    params_inserted params_inserted_cursor no_question_block
    param_count param_name split_params tab_align param_upper param_lower param_start param_decimals
    param_fill param_status param_count_invalid param_error_name param_error_number
    param_error_decimals param_error_bounds param_error_start param_error_fixed param_error_grid
    param_partial_decimals
    whole_negative_integer
    help_comment help_insert_params help_format
    fs_title fs_menu fs_current_table
    fs_example_linear fs_example_quadratic fs_example_exponential fs_example_logarithm
    fs_example_sine fs_example_power fs_example_reciprocal
    fs_start fs_stop fs_load_current fs_copy_selected fs_copy_all fs_help
    fs_engine fs_native fs_optimizer fs_functions fs_all_functions fs_algebra_only fs_no_trig
    fs_result_limit fs_sort_metric fs_budget fs_difficulty fs_difficulty_level fs_difficulty_note
    fs_metric_sse fs_metric_rmse fs_metric_mae fs_metric_max fs_metric_r2 fs_metric_r
    fs_data_tab fs_result_tab fs_help_tab fs_data_hint fs_data_summary fs_predictors fs_response
    fs_waiting fs_preparing
    fs_progress fs_completed fs_cancelled fs_no_result fs_failed fs_copied_selected fs_copied_all
    fs_select_formula fs_nothing_selected fs_bad_sheet fs_clipboard_error fs_no_table fs_progress_hint
    fs_col_rank fs_col_formula fs_col_parameters fs_col_value_formula fs_col_sse fs_col_rmse
    fs_col_mae fs_col_max_abs fs_col_r2 fs_col_r fs_col_complexity fs_col_fe fs_help_text
    fs_all_results fs_py_iterations fs_time_budget fs_per_candidate_fe fs_py_timeout fs_poly_degree
    fs_engine_preparing fs_engine_starting fs_engine_searching fs_live_found fs_scope_required
    fs_engine_timeout fs_engine_unavailable fs_pysr_invalid_data fs_aif_invalid_data fs_engine_failed
    fs_diag_title fs_diag_linear fs_diag_nonlinear fs_diag_bound
    fs_refine_title fs_refine_added fs_refine_failed
    fs_col_sort_asc fs_col_sort_desc fs_col_filter fs_col_clear_filter fs_col_copy fs_plot_column
    fs_filter_prompt fs_filter_invalid
    fs_engine_help fs_optimizer_help fs_functions_help fs_result_limit_help fs_budget_help fs_difficulty_help
    form_current_model form_load_example form_example_hint
    workspace_examples_help experiment_examples_help wizard_examples_help
    E001 E002 E003 E010 E011 E012 E013 E020 E021 E022 E023 E024 E025 E026 E027 E028 E029 E030
    E031 E032 E033 E034 E035 E040 E041 E050 E051 E052 E053 E054 E055 E056 E057 E058 E059 E060
""".split())
_FIELDS = {"error_location": ("column", "line"), "archive_named": ("name",)}
_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")

_LATIN = ("Segoe UI", "Noto Sans", "Helvetica Neue", "Arial", "DejaVu Sans")
_FONTS = {
    "zh_CN": ("Microsoft YaHei UI", "Microsoft YaHei", "微软雅黑", "PingFang SC",
              "Noto Sans CJK SC", "Source Han Sans SC", "SimSun", "宋体"),
    "zh_TW": ("Microsoft JhengHei UI", "Microsoft JhengHei", "微軟正黑體", "PingFang TC",
              "Noto Sans CJK TC", "Source Han Sans TC", "PMingLiU", "新細明體"),
    "ja_JP": ("Yu Gothic UI", "Meiryo UI", "Meiryo", "メイリオ", "Hiragino Sans",
              "Noto Sans CJK JP", "Source Han Sans JP", "MS Gothic"),
    "ko_KR": ("Malgun Gothic", "맑은 고딕", "Apple SD Gothic Neo", "Noto Sans CJK KR",
              "Source Han Sans KR", "Gulim"),
}
_catalogs: dict[str, dict[str, str]] | None = None
_lock = RLock()


def choose_font(code: str, available_fonts: Iterable[str]) -> str:
    """Use the spelling reported by the host. Never load, download or install a font."""
    if code not in LANGUAGES:
        raise KeyError(code)
    available = {font.casefold(): font for font in available_fonts}
    for candidate in _FONTS.get(code, _LATIN):
        if candidate.casefold() in available:
            return available[candidate.casefold()]
    return "TkDefaultFont"


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate message key {key!r}")
        result[key] = value
    return result


def _decode(code: str, raw: str) -> dict[str, str]:
    messages = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(messages, dict):
        raise ValueError(f"Expected a message object for {code}")
    if messages.keys() != _KEYS:
        raise ValueError(f"{code} missing {sorted(_KEYS - messages.keys())}, "
                         f"unexpected {sorted(messages.keys() - _KEYS)}")
    for key, text in messages.items():
        if (not isinstance(text, str) or "\0" in text or
                not any(unicodedata.category(ch)[0] not in "CZ" for ch in text)):
            raise ValueError(f"Invalid text for {code}.{key}")
        text.encode("utf-8")  # Reject isolated surrogates from JSON escapes.
        # Only plain named fields, each exactly once. No lookups, conversions or format specs.
        fields = tuple(sorted(_PLACEHOLDER.findall(text)))
        literal = _PLACEHOLDER.sub("", text)
        if fields != _FIELDS.get(key, ()) or "{" in literal or "}" in literal:
            raise ValueError(f"Invalid placeholders for {code}.{key}")
    return messages


def verify_catalogs() -> dict[str, int]:
    """Check all locales from disk as one unit. Do not publish a partial or stale set."""
    from .logging_api import get_logger

    global _catalogs
    log = get_logger(__name__)
    started = perf_counter()
    log.info("语言资源检查开始，注册语种 %d", len(LANGUAGES))
    with _lock:
        try:
            directory = resource_path("resources/i18n")
            if directory.is_symlink() or directory.is_junction():
                raise ValueError("Linked locale directory")
            expected = {f"{code}.json" for code in LANGUAGES}
            actual = {p.name for p in directory.iterdir() if p.suffix.casefold() == ".json"}
            if actual != expected:
                raise ValueError(f"Unexpected locale file set {sorted(actual ^ expected)}")
            loaded = {}
            for code in LANGUAGES:
                file = directory / f"{code}.json"
                if file.is_symlink() or not file.is_file():
                    raise ValueError(f"Invalid locale file for {code}")
                loaded[code] = _decode(code, file.read_text(encoding="utf-8"))
            _catalogs = loaded
        except Exception:
            _catalogs = None
            log.exception("语言资源检查失败，耗时 %.3fs", perf_counter() - started)
            raise
    log.info("语言资源检查完成，语种 %d，每语 %d 项，耗时 %.3fs",
             len(loaded), len(_KEYS), perf_counter() - started)
    return {"languages": len(loaded), "keys": len(_KEYS), "entries": len(loaded) * len(_KEYS)}


def has_message(key: str, *, plain=False) -> bool:
    """Only messages without required fields can be used as standalone reasons."""
    return isinstance(key, str) and key in _KEYS and (not plain or key not in _FIELDS)


def tr(code: str, key: str, **params) -> str:
    """Render a registered message using exactly its declared fields, with no fallback."""
    if code not in LANGUAGES or key not in _KEYS:
        raise KeyError((code, key))
    if tuple(sorted(params)) != _FIELDS.get(key, ()):
        raise ValueError(f"Invalid arguments for {code}.{key}")
    with _lock:
        if _catalogs is None:
            verify_catalogs()
        text = _catalogs[code][key]
    return text.format_map(params) if params else text

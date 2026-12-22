# GitPulse AI — Gereksinim izlenebilirliği

Bu tablo `docs/REQUIREMENTS.md` içindeki her gereksinim kimliği için, kimliği anan test
dosyalarını listeler. Testlerden üretilir:
`python -m tests.support.traceability --write`. Doğruluğunu
`tests/unit/test_traceability.py` denetler.

Bir test dosyasının kimliği anması, gereksinimin her yönünün test edildiğinin kanıtı
değildir; gözden geçirme için bir işarettir. Kanıt, testlerin sonuçlarıdır. Canlı GitHub,
dil modeli, Docker ve tarayıcı testleri ayrıca açıkça seçilerek çalıştırılır
(`-m live`, `--gitpulse-db`, `-m e2e`).

| Kimlik | Test dosyaları |
|---|---|
| FR-001 | `tests/e2e/test_repository_browser.py`, `tests/integration/test_repositories_db.py`, `tests/unit/test_repository_input.py` |
| FR-002 | `tests/integration/test_repositories_db.py`, `tests/unit/test_repository_input.py` |
| FR-003 | `tests/integration/test_repositories_db.py` |
| FR-004 | `tests/integration/test_repositories_db.py` |
| FR-005 | `tests/integration/test_repositories_db.py` |
| FR-006 | `tests/integration/test_commit_sync_db.py`, `tests/integration/test_repositories_db.py` |
| FR-007 | `tests/e2e/test_repository_browser.py`, `tests/integration/test_repositories_db.py`, `tests/js/sync.test.mjs` |
| FR-008 | `tests/unit/test_github_client.py` |
| FR-009 | `tests/unit/test_commit_sync.py` |
| FR-010 | `tests/unit/test_commit_sync.py` |
| FR-011 | `tests/unit/test_pull_request_sync.py` |
| FR-012 | `tests/unit/test_issue_sync.py` |
| FR-013 | `tests/integration/test_issue_sync_db.py`, `tests/integration/test_pull_request_sync_db.py`, `tests/unit/test_issue_sync.py`, `tests/unit/test_pull_request_sync.py` |
| FR-014 | `tests/unit/test_github_client.py` |
| FR-015 | `tests/integration/test_commit_sync_db.py` |
| FR-016 | `tests/unit/test_github_client.py` |
| FR-017 | `tests/integration/test_commit_sync_db.py` |
| FR-018 | `tests/integration/test_relation_sync_db.py` |
| FR-019 | `tests/integration/test_relation_sync_db.py` |
| FR-020 | `tests/integration/test_evidence_db.py` |
| FR-021 | `tests/api/test_sync_runs_api.py`, `tests/integration/test_sync_runs_api_db.py`, `tests/integration/test_sync_service_db.py` |
| FR-022 | `tests/integration/test_sync_service_db.py`, `tests/unit/test_sync_service.py` |
| FR-023 | `tests/api/test_sync_runs_api.py`, `tests/integration/test_sync_runs_api_db.py`, `tests/integration/test_sync_service_db.py` |
| FR-024 | `tests/api/test_sync_runs_api.py`, `tests/integration/test_sync_service_db.py` |
| FR-025 | `tests/integration/test_sync_service_db.py` |
| FR-026 | `tests/integration/test_sync_runs_api_db.py`, `tests/integration/test_sync_service_db.py` |
| FR-027 | `tests/integration/test_sync_service_db.py` |
| FR-028 | `tests/e2e/test_dashboard_browser.py`, `tests/integration/test_analytics_db.py`, `tests/js/overview.test.mjs` |
| FR-029 | `tests/e2e/test_dashboard_browser.py`, `tests/integration/test_analytics_db.py`, `tests/js/overview.test.mjs`, `tests/unit/test_metrics.py` |
| FR-030 | `tests/e2e/test_dashboard_browser.py`, `tests/integration/test_analytics_db.py`, `tests/js/overview.test.mjs`, `tests/unit/test_metrics.py` |
| FR-031 | `tests/e2e/test_dashboard_browser.py`, `tests/integration/test_analytics_db.py`, `tests/js/overview.test.mjs` |
| FR-032 | `tests/e2e/test_dashboard_browser.py`, `tests/integration/test_analytics_db.py`, `tests/js/overview.test.mjs` |
| FR-033 | `tests/e2e/test_analysis_browser.py`, `tests/integration/test_timeline_compare_db.py`, `tests/js/analysis.test.mjs`, `tests/unit/test_timeline.py` |
| FR-034 | `tests/e2e/test_analysis_browser.py`, `tests/integration/test_timeline_compare_db.py`, `tests/js/analysis.test.mjs`, `tests/unit/test_timeline.py` |
| FR-035 | `tests/e2e/test_analysis_browser.py`, `tests/integration/test_health_db.py`, `tests/js/analysis.test.mjs`, `tests/unit/test_health.py` |
| FR-036 | `tests/e2e/test_analysis_browser.py`, `tests/integration/test_health_db.py`, `tests/js/analysis.test.mjs`, `tests/unit/test_health.py` |
| FR-037 | `tests/e2e/test_analysis_browser.py`, `tests/integration/test_health_db.py`, `tests/js/analysis.test.mjs`, `tests/unit/test_health.py` |
| FR-038 | `tests/e2e/test_analysis_browser.py`, `tests/integration/test_timeline_compare_db.py`, `tests/js/analysis.test.mjs`, `tests/unit/test_timeline.py` |
| FR-039 | `tests/e2e/test_analysis_browser.py`, `tests/e2e/test_dashboard_browser.py`, `tests/integration/test_analytics_db.py`, `tests/integration/test_health_db.py`, `tests/integration/test_report_basis_db.py`, `tests/integration/test_timeline_compare_db.py` (+3) |
| FR-040 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_chat_service_db.py`, `tests/integration/test_evidence_db.py`, `tests/js/chat_reports.test.mjs` |
| FR-041 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_chat_service_db.py`, `tests/integration/test_evidence_db.py`, `tests/js/chat_reports.test.mjs`, `tests/unit/test_retrieval.py` |
| FR-042 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_chat_service_db.py`, `tests/integration/test_evidence_db.py`, `tests/js/chat_reports.test.mjs` |
| FR-043 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_chat_service_db.py`, `tests/js/chat_reports.test.mjs` |
| FR-044 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_chat_service_db.py`, `tests/js/chat_reports.test.mjs`, `tests/unit/test_llm_client.py` |
| FR-045 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_chat_service_db.py`, `tests/js/chat_reports.test.mjs`, `tests/unit/test_answer_gate.py` |
| FR-046 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_chat_service_db.py`, `tests/js/chat_reports.test.mjs`, `tests/unit/test_retrieval.py` |
| FR-047 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_chat_api_db.py`, `tests/js/chat_reports.test.mjs` |
| FR-048 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_chat_api_db.py`, `tests/integration/test_chat_service_db.py`, `tests/js/chat_reports.test.mjs`, `tests/unit/test_config.py`, `tests/unit/test_llm_client.py` |
| FR-049 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_chat_service_db.py`, `tests/integration/test_evidence_db.py`, `tests/js/chat_reports.test.mjs` |
| FR-050 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_report_basis_db.py`, `tests/integration/test_report_narrative_db.py`, `tests/integration/test_reports_api_db.py`, `tests/js/chat_reports.test.mjs`, `tests/unit/test_report_basis.py` |
| FR-051 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_report_basis_db.py`, `tests/integration/test_reports_api_db.py`, `tests/js/chat_reports.test.mjs`, `tests/unit/test_report_basis.py` |
| FR-052 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_report_narrative_db.py`, `tests/integration/test_reports_api_db.py`, `tests/js/chat_reports.test.mjs`, `tests/unit/test_report_gate.py` |
| FR-053 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_report_narrative_db.py`, `tests/integration/test_reports_api_db.py`, `tests/js/chat_reports.test.mjs`, `tests/unit/test_report_gate.py` |
| FR-054 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_report_narrative_db.py`, `tests/integration/test_reports_api_db.py`, `tests/integration/test_schema.py`, `tests/js/chat_reports.test.mjs`, `tests/unit/test_domain.py` |
| FR-055 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_reports_api_db.py`, `tests/js/chat_reports.test.mjs` |
| FR-056 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_reports_api_db.py`, `tests/js/chat_reports.test.mjs` |
| FR-057 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_reports_api_db.py`, `tests/js/chat_reports.test.mjs`, `tests/unit/test_report_export.py` |
| FR-058 | `tests/api/test_app_shell.py`, `tests/api/test_web_shell.py`, `tests/e2e/test_acceptance_browser.py`, `tests/e2e/test_web_shell_browser.py`, `tests/js/logic.test.mjs` |
| FR-059 | `tests/e2e/test_repository_browser.py`, `tests/js/home.test.mjs`, `tests/js/sync.test.mjs` |
| FR-060 | `tests/e2e/test_dashboard_browser.py`, `tests/js/overview.test.mjs` |
| FR-061 | `tests/e2e/test_analysis_browser.py`, `tests/js/analysis.test.mjs` |
| FR-062 | `tests/e2e/test_analysis_browser.py`, `tests/js/analysis.test.mjs` |
| FR-063 | `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_chat_api_db.py`, `tests/js/chat_reports.test.mjs` |
| FR-064 | `tests/e2e/test_acceptance_browser.py`, `tests/e2e/test_chat_reports_browser.py`, `tests/integration/test_reports_api_db.py`, `tests/js/chat_reports.test.mjs` |
| FR-065 | `tests/api/test_web_shell.py`, `tests/e2e/test_repository_browser.py`, `tests/e2e/test_web_shell_browser.py`, `tests/js/api.test.mjs`, `tests/js/chat_reports.test.mjs`, `tests/js/dom.test.mjs` (+2) |
| FR-066 | `tests/api/test_web_shell.py`, `tests/e2e/test_repository_browser.py`, `tests/e2e/test_web_shell_browser.py`, `tests/js/dom.test.mjs`, `tests/js/home.test.mjs` |
| SAFE-001 | `tests/unit/test_isolation.py` |
| SAFE-002 | `tests/unit/test_isolation.py` |
| SAFE-003 | `tests/unit/test_isolation.py` |
| SAFE-004 | `tests/unit/test_isolation.py` |
| SAFE-005 | `tests/unit/test_isolation.py` |
| SAFE-006 | `tests/unit/test_isolation.py` |
| SAFE-007 | `tests/unit/test_isolation.py` |
| SAFE-008 | `tests/api/test_app_shell.py`, `tests/api/test_health.py`, `tests/integration/test_db_identity.py`, `tests/unit/test_config.py`, `tests/unit/test_db_layer.py`, `tests/unit/test_isolation.py` |
| SAFE-009 | `tests/integration/test_db_identity.py`, `tests/unit/test_db_layer.py` |
| SAFE-010 | `tests/unit/test_isolation.py` |
| SAFE-011 | `tests/unit/test_isolation.py` |
| SAFE-012 | `tests/integration/test_migrations.py`, `tests/unit/test_db_layer.py`, `tests/unit/test_migration_guard.py` |
| SAFE-013 | `tests/unit/test_isolation.py` |
| SAFE-014 | `tests/unit/test_architecture.py` |
| SAFE-015 | `tests/unit/test_config.py`, `tests/unit/test_isolation.py`, `tests/unit/test_logging.py` |
| SAFE-016 | `tests/unit/test_isolation.py` |
| SEC-001 | `tests/unit/test_architecture.py`, `tests/unit/test_github_client.py` |
| SEC-002 | `tests/integration/test_evidence_db.py` |
| SEC-003 | `tests/unit/test_llm_client.py` |
| SEC-004 | `tests/unit/test_github_client.py` |
| SEC-005 | `tests/api/test_web_shell.py`, `tests/integration/test_chat_service_db.py`, `tests/integration/test_evidence_db.py`, `tests/js/dom.test.mjs` |
| SEC-006 | `tests/integration/test_chat_service_db.py` |
| SEC-007 | `tests/integration/test_chat_api_db.py`, `tests/integration/test_chat_service_db.py` |
| SEC-008 | `tests/api/test_web_shell.py` |
| SEC-009 | `tests/api/test_app_shell.py` |
| SEC-010 | `tests/integration/test_chat_service_db.py`, `tests/js/chat_reports.test.mjs` |
| NFR-001 | `tests/unit/test_architecture.py` |
| NFR-002 | `tests/api/test_web_shell.py` |
| NFR-003 | `tests/e2e/test_acceptance_browser.py`, `tests/unit/test_isolation.py` |
| NFR-004 | `tests/api/test_app_shell.py` |
| NFR-005 | `tests/integration/test_analytics_db.py` |
| NFR-006 | `tests/js/sync.test.mjs` |
| NFR-007 | `tests/js/api.test.mjs` |
| NFR-008 | `tests/api/test_web_shell.py` |
| NFR-009 | `tests/unit/test_architecture.py` |
| NFR-010 | `tests/unit/test_architecture.py` |
| NFR-011 | `tests/unit/test_architecture.py` |
| NFR-012 | `tests/integration/test_report_basis_db.py`, `tests/unit/test_report_basis.py` |
| NFR-013 | `tests/unit/test_logging.py` |
| NFR-014 | `tests/unit/test_docs.py` |
| AT-01 | `tests/e2e/test_acceptance_browser.py`, `tests/e2e/test_repository_browser.py`, `tests/integration/test_repositories_db.py` |
| AT-02 | `tests/integration/test_sync_service_db.py` |
| AT-03 | `tests/integration/test_relation_sync_db.py` |
| AT-04 | `tests/e2e/test_acceptance_browser.py`, `tests/e2e/test_repository_browser.py` |
| AT-05 | `tests/e2e/test_acceptance_browser.py`, `tests/e2e/test_dashboard_browser.py` |
| AT-06 | `tests/e2e/test_acceptance_browser.py`, `tests/e2e/test_analysis_browser.py`, `tests/integration/test_timeline_compare_db.py` |
| AT-07 | `tests/e2e/test_acceptance_browser.py`, `tests/e2e/test_analysis_browser.py` |
| AT-08 | `tests/e2e/test_acceptance_browser.py`, `tests/e2e/test_chat_reports_browser.py` |
| AT-09 | `tests/e2e/test_acceptance_browser.py`, `tests/e2e/test_chat_reports_browser.py` |
| AT-10 | `tests/e2e/test_acceptance_browser.py`, `tests/e2e/test_chat_reports_browser.py` |
| AT-11 | `tests/e2e/test_acceptance_browser.py`, `tests/e2e/test_analysis_browser.py`, `tests/e2e/test_chat_reports_browser.py`, `tests/e2e/test_dashboard_browser.py`, `tests/e2e/test_repository_browser.py`, `tests/e2e/test_web_shell_browser.py` |
| AT-12 | `tests/unit/test_isolation.py` |
| AT-13 | `tests/unit/test_migration_guard.py` |
| AT-14 | `tests/unit/test_isolation.py` |
| AT-15 | `tests/unit/test_architecture.py`, `tests/unit/test_docs.py` |

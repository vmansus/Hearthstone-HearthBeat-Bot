"""Curated source export, excluding local diagnostics, credentials and binaries."""
from pathlib import Path
import argparse
import zipfile

ROOT=Path(__file__).resolve().parents[1]
ROOT_FILES={'local_lab.py','tests/decision_sample.fixture','tools/NativeDecision.cs',
    'tools/build_delta.py','tools/stage_native_engine.py','tools/prepare_local_ai.py','tools/provision_ai.py','desktop_app.py','main.py','FSM_action.py','click.py','get_screen.py',
    'log_op.py','log_state.py','power_log.py','print_info.py','json_op.py',
    'strategy.py','strategy_entity.py','manual_controller.py','web_ui.py',
    'requirements.txt','requirements-dev.txt','requirements-lock.txt','README.md','LICENSE','THIRD_PARTY_NOTICES.md',
    'CONTRIBUTING.md','SECURITY.md','AGENTS.md','.gitignore','EmberArk.spec','EmberArk.OneFile.spec','release_launcher.py','stable_launcher.py','HearthBeat.Entry.spec'}


def source_files():
    files=[ROOT/name for name in sorted(ROOT_FILES)]
    for directory in ('src','constants','tests'):
        files.extend(path for path in (ROOT/directory).rglob('*.py') if '__pycache__' not in path.parts)
    files.extend(path for path in (ROOT/'web').rglob('*') if path.suffix in ('.html','.css','.js'))
    files.append(ROOT/'docs/architecture.md')
    files.append(ROOT/'docs/support-status.md')
    files.append(ROOT/'docs/dependency-provenance.md')
    files.append(ROOT/'docs/RELEASING.md')
    files.append(ROOT/'docs/PUBLICATION.md')
    files.append(ROOT/'tools/publication-upstream-metadata.json')
    files.append(ROOT/'src/native_ui/contracts/abi.json')
    files.extend(path for path in (ROOT/'tests/fixtures').rglob('*') if path.suffix in ('.json','.txt'))
    files.extend((ROOT/'.github').rglob('*.yml'))
    files.extend((ROOT/'.github').rglob('*.md'))
    files.append(ROOT/'.github/CODEOWNERS')
    files.append(ROOT/'.github/repository-settings.json')
    files.extend(p for p in (ROOT/'src/native_ui').rglob('*') if p.suffix in ('.cs','.csproj','.props') and not {'obj','bin'}.intersection(p.relative_to(ROOT/'src/native_ui').parts))
    files.extend((ROOT/'assets'/name) for name in ('hearthbeat.svg','hearthbeat.ico','hearthbeat.png'))
    for name in ('build_emberark.ps1','build_ui_reader.ps1','export_source.py','fetch_cards.py','verify_source_release.py',
                 'build_local_release.ps1','build_runtime_from_bundle.py','package_payload.py','prepare_ocr_models.py',
                 'verify_components.py','finish_local_release.py','verify_single_exe.py','audit_publication.py','build_brand_assets.py','verify_reference_contracts.py',
                 'check_change_policy.py','finalize_ci_release.py','publish_github_release.py','configure_repository.py','verify_update_handoff.py','build_update_index.py','verify_incremental_update.py','verify_stable_entry.py','benchmark_native_gate.py'):files.append(ROOT/'tools'/name)
    return files


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(args.output,'w',zipfile.ZIP_DEFLATED) as archive:
        for path in source_files():
            if not path.is_file():raise FileNotFoundError('Required source file missing: '+str(path))
            archive.write(path,'HearthBeat-Bot/'+path.relative_to(ROOT).as_posix())
        if __import__('os').environ.get('GITHUB_ACTIONS') == 'true':
            import subprocess
            from prepare_local_ai import REV
            # Only export tracked upstream sources from the pinned commit.
            archive.writestr('upstream/HearthMagician-'+REV+'.zip', subprocess.check_output([
                'git','archive','--format=zip',REV
            ], cwd=ROOT/'.local-lab/HearthMagician'), compress_type=zipfile.ZIP_STORED)
    print(args.output.resolve())


if __name__=='__main__':main()

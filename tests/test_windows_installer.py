"""What the Windows installer adds to Explorer's menu, it takes away again, and a trial adds nothing. Data in WSL goes only when
that is wanted. The window program opens every external link itself, so its opener plugin registers no click handler."""

import re
from pathlib import Path

import pytest

from ma_core import desktop

SCRIPT = Path(__file__).resolve().parent.parent / "packaging" / "windows" / "installer.nsi"
MAIN_RS = Path(__file__).resolve().parent.parent / "desktop" / "src" / "main.rs"


@pytest.mark.skipif(not SCRIPT.is_file(), reason="not a source checkout")
def test_explorer_menu_entries():
    script = SCRIPT.read_text(encoding="utf-8")
    keys = dict(re.findall(r'^!define (MENU_\w+) "(.+)"$', script, re.M))
    assert set(keys.values()) == {rf"Software\Classes\Directory\{place}shell\BrainSwat" for place in ("", "Background\\")}
    entry = re.search(r"!macro ExplorerMenu key\n(.*?)!macroend", script, re.S)[1]
    assert """WriteRegStr HKCU "${key}\\command" "" '"$INSTDIR\\BrainSwat.exe" --open "%V"'""" in entry
    assert "$(OPEN_WITH)" in entry and "HKLM" not in script.split("Section\n", 1)[1]
    install, uninstall = (re.search(rf"^Section{name}\n(.*?)^SectionEnd", script, re.S | re.M)[1] for name in ("", " Uninstall"))
    real = install.split('${If} $Trial == ""', 1)[1].split("${Else}", 1)[0]
    for name in keys:
        assert script.count(f'!insertmacro ExplorerMenu "${{{name}}}"') == real.count(f'!insertmacro ExplorerMenu "${{{name}}}"') == 1
        assert uninstall.split('${If} $Trial == ""', 1)[1].count(f'DeleteRegKey HKCU "${{{name}}}"') == 1


@pytest.mark.skipif(not SCRIPT.is_file(), reason="not a source checkout")
def test_data_in_wsl_is_deleted_only_after_a_yes():
    uninstall = re.search(r"^Section Uninstall\n(.*?)^SectionEnd", SCRIPT.read_text(encoding="utf-8"), re.S | re.M)[1]
    asks = uninstall.split(f"${{If}} $0 == {desktop.DATA_IN_WSL} ", 1)[1]
    assert "uninstall-wsl-data" in desktop.ACTIONS and uninstall.count("uninstall-wsl-data") == 1
    assert re.search(r'MB_DEFBUTTON2 "\$\(DATA_WSL\)" /SD IDNO IDNO keep\n.*uninstall-wsl-data', asks)
    assert 'StrCpy $3 "gone"\n    ${Else}\n      MessageBox MB_OK|MB_ICONEXCLAMATION "$(LEFT_IN_WSL)"' in asks


@pytest.mark.skipif(not MAIN_RS.is_file(), reason="not a source checkout")
def test_opener_plugin_leaves_external_links_to_the_window():
    main = MAIN_RS.read_text(encoding="utf-8")
    assert "tauri_plugin_opener::Builder::new().open_js_links_on_click(false).build()" in main
    assert "tauri_plugin_opener::init()" not in main

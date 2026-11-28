# Copied into the build dir (rather than install_data + rename) so the tests
# below can validate the file under its real name.
desktop_file = configure_file(
  input: 'io.github.AronCalvert.Workouts.desktop.in',
  output: 'io.github.AronCalvert.Workouts.desktop',
  copy: true,
  install: true,
  install_dir: get_option('datadir') / 'applications',
)

desktop_utils = find_program('desktop-file-validate', required: false)
if desktop_utils.found()
  test('Validate desktop file', desktop_utils, args: [desktop_file])
endif

install_data(
  'icons/hicolor/scalable/apps/io.github.AronCalvert.Workouts.svg',
  install_dir: get_option('datadir') / 'icons/hicolor/scalable/apps',
)

install_data(
  'icons/hicolor/symbolic/apps/io.github.AronCalvert.Workouts-symbolic.svg',
  install_dir: get_option('datadir') / 'icons/hicolor/symbolic/apps',
)

metainfo_file = configure_file(
  input: 'io.github.AronCalvert.Workouts.metainfo.xml.in',
  output: 'io.github.AronCalvert.Workouts.metainfo.xml',
  copy: true,
  install: true,
  install_dir: get_option('datadir') / 'metainfo',
)

install_data(
  'screenshots/workouts-tab.png',
  'screenshots/workout-example.png',
  'screenshots/rep-exercise.png',
  'screenshots/hold-exercise.png',
  'screenshots/workout-complete.png',
  'screenshots/history-tab.png',
  install_dir: get_option('datadir') / 'metainfo/screenshots',
)

# appstreamcli replaces the deprecated appstream-util.
appstreamcli = find_program('appstreamcli', required: false)
if appstreamcli.found()
  test('Validate metainfo file', appstreamcli,
    args: ['validate', '--no-net', '--explain', metainfo_file],
  )
endif

install_data(
  'io.github.AronCalvert.Workouts.gschema.xml',
  install_dir: get_option('datadir') / 'glib-2.0/schemas',
)

install_data(
  'ui/shortcuts.ui',
  install_dir: pkgdatadir / 'data/ui',
)

Pod::Spec.new do |s|
  s.name           = 'PaceforgeStatusBar'
  s.version        = '1.0.0'
  s.summary        = 'The status bar style, answered by the root view controller'
  s.license        = 'MIT'
  s.author         = 'PaceForge'
  s.homepage       = 'https://paceforge.fr'
  s.platforms      = { :ios => '16.4' }
  s.swift_version  = '5.9'
  s.source         = { git: 'https://github.com/fneyron/paceforge.git' }
  s.static_framework = true
  s.dependency 'ExpoModulesCore'
  s.source_files   = '*.swift'
  s.pod_target_xcconfig = { 'DEFINES_MODULE' => 'YES' }
end

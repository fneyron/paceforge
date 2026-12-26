// Under UIKit's scenes (app.json expo-build-properties ios.enableSceneSupport, which the iOS 27 SDK requires), Expo starts
// React Native when a screen connects. iOS connects none when it wakes the closed app for a weigh-in or a night
// (HealthKit) or for its background task: no JavaScript would run and nothing would be sent (expo/expo#52878).
// Without a screen after two seconds, the app starts in a window of its own, as it did before scenes, and the screen that
// connects later takes that window over (PaceforgeSceneDelegate, named in Info.plist). Listed in app.json before expo-build-properties, whose change to the
// AppDelegate comes first. To remove once Expo starts the app by itself in this case.
const { withAppDelegate, withInfoPlist } = require('@expo/config-plugins');

const RETURN = '    return super.application(application, didFinishLaunchingWithOptions: launchOptions)\n  }\n';
const MARK = 'class PaceforgeSceneDelegate';

const METHODS = `
  /// The window the app was started in without a screen, until a screen takes it.
  var windowWithoutScreen: UIWindow?
  var codeRanWithoutScreen = false
  @objc func codeRan() { if windowWithoutScreen != nil { codeRanWithoutScreen = true } }

  func startWithoutScreen() {
    guard window == nil, let factory = reactNativeFactory else { return }
    let window = UIWindow(frame: UIScreen.main.bounds)
    self.window = window
    windowWithoutScreen = window
#if targetEnvironment(simulator)
    NotificationCenter.default.addObserver(self, selector: #selector(codeRan), name: NSNotification.Name("RCTInstanceDidLoadBundle"), object: nil)
#endif
    factory.startReactNative(withModuleName: reactNativeFactoryModuleName, in: window, launchOptions: nil)
  }
`;

const SCENE_DELEGATE = `
@objc(PaceforgeSceneDelegate)
class PaceforgeSceneDelegate: ExpoAppSceneDelegate {
  override func scene(
    _ scene: UIScene,
    willConnectTo session: UISceneSession,
    options connectionOptions: UIScene.ConnectionOptions
  ) {
    guard let windowScene = scene as? UIWindowScene,
      let appDelegate = UIApplication.shared.delegate as? AppDelegate,
      let window = appDelegate.windowWithoutScreen else {
      super.scene(scene, willConnectTo: session, options: connectionOptions)
      return
    }
    let connect = {
      appDelegate.windowWithoutScreen = nil
      window.windowScene = windowScene
      window.frame = windowScene.coordinateSpace.bounds
      self.window = window
      window.makeKeyAndVisible()
      // The app already runs: a link that opens this screen reaches it as any other link
      self.scene(scene, openURLContexts: connectionOptions.urlContexts)
      connectionOptions.userActivities.forEach { self.scene(scene, continue: $0) }
    }
#if targetEnvironment(simulator)
    // Simulator check: the screen waits, and the app's code has run by then (in the background it draws next to nothing)
    if ProcessInfo.processInfo.environment["PF_START_WITHOUT_SCREEN"] != nil {
      DispatchQueue.main.asyncAfter(deadline: .now() + 10) {
        try? (appDelegate.codeRanWithoutScreen ? "ran" : "not run").write(
          to: FileManager.default.temporaryDirectory.appendingPathComponent("pf-started-without-screen"), atomically: true, encoding: .utf8)
        connect()
      }
      return
    }
#endif
    connect()
  }
}
`;

const START = `    // iOS connects no screen when it wakes the closed app in the background
    var delay = 2.0
#if targetEnvironment(simulator)
    // Simulator check (.github/workflows/mobile.yml): this start, before the screen
    if ProcessInfo.processInfo.environment["PF_START_WITHOUT_SCREEN"] != nil { delay = 0 }
#endif
    if delay == 0 {
      startWithoutScreen()
    } else {
      DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in self?.startWithoutScreen() }
    }

`;

module.exports = config => withAppDelegate(withInfoPlist(config, result => {
  const scenes = result.modResults.UIApplicationSceneManifest?.UISceneConfigurations?.UIWindowSceneSessionRoleApplication;
  if (scenes?.length !== 1 || scenes[0].UISceneDelegateClassName !== 'EXExpoAppSceneDelegate') {
    throw new Error('with-background-start: Info.plist has not the scene of Expo SDK 57 with ios.enableSceneSupport.');
  }
  scenes[0].UISceneDelegateClassName = 'PaceforgeSceneDelegate';
  return result;
}), result => {
  const { contents } = result.modResults;
  if (contents.includes(MARK)) return result;
  if (!contents.includes('ExpoReactNativeFactoryProvider {') || contents.split(RETURN).length !== 2) {
    throw new Error('with-background-start: the AppDelegate is not the one of Expo SDK 57 with ios.enableSceneSupport.');
  }
  result.modResults.contents = contents.replace(RETURN, () => START + RETURN + METHODS) + SCENE_DELEGATE;
  return result;
});

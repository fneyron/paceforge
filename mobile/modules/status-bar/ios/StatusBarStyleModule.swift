import ExpoModulesCore

/// iOS asks this controller for the status bar's style each time it draws it. React Native's StatusBar instead calls
/// UIApplication's deprecated setter once per change (UIViewControllerBasedStatusBarAppearance = NO): a call iOS drops
/// is never repeated, and apps built with the iOS 27 SDK have no such setter any more (react/react-native#58758).
final class StatusBarViewController: UIViewController {
  static var style: UIStatusBarStyle = .default

  override var preferredStatusBarStyle: UIStatusBarStyle { Self.style }
}

public final class StatusBarReactDelegateHandler: ExpoReactDelegateHandler {
  public override func createRootViewController() -> UIViewController? {
    StatusBarViewController()
  }
}

public final class StatusBarStyleModule: Module {
  public func definition() -> ModuleDefinition {
    Name("PaceforgeStatusBar")

    // light: white text, for a dark page
    AsyncFunction("setLight") { (light: Bool) in
      StatusBarViewController.style = light ? .lightContent : .darkContent
      for case let scene as UIWindowScene in UIApplication.shared.connectedScenes {
        scene.windows.forEach { $0.rootViewController?.setNeedsStatusBarAppearanceUpdate() }
      }
    }.runOnQueue(.main)
  }
}

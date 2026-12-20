// Release signing for Google Play, read by Gradle from the environment at build time:
// the generated android/ project holds no key, password or path. Without
// PF_ANDROID_KEYSTORE the release build keeps the debug key (the installable test APK of
// mobile.yml). The Play workflow (android-play.yml) sets the upload key from GitHub
// secrets and PF_ANDROID_VERSION_CODE, which must grow with every upload to Play.
const { withAppBuildGradle } = require('@expo/config-plugins');

const MARK = '// PaceForge release signing';

const signingConfig = `
        ${MARK}
        if (System.getenv('PF_ANDROID_KEYSTORE')) {
            release {
                storeFile file(System.getenv('PF_ANDROID_KEYSTORE'))
                storePassword System.getenv('PF_ANDROID_KEYSTORE_PASSWORD')
                keyAlias System.getenv('PF_ANDROID_KEY_ALIAS')
                keyPassword System.getenv('PF_ANDROID_KEY_PASSWORD')
            }
        }`;

function apply(gradle) {
  if (gradle.includes(MARK)) return gradle;
  const steps = [
    // the release build type signs with it when it is there
    [
      /(release \{\n(?:[^\n]*\n)*?\s*)signingConfig signingConfigs\.debug/,
      (_, head) => head + "signingConfig System.getenv('PF_ANDROID_KEYSTORE') ? signingConfigs.release : signingConfigs.debug",
    ],
    // the upload key, next to the debug key (after the build type, whose pattern would match its block)
    [/signingConfigs \{\n/, match => match + signingConfig.replace(/^\n/, '') + '\n'],
    // Play refuses an upload whose versionCode is not above the last one
    [/versionCode \d+/, match => `versionCode((System.getenv('PF_ANDROID_VERSION_CODE') ?: '${match.split(' ')[1]}').toInteger())`],
  ];
  for (const [pattern, replace] of steps) {
    if (!pattern.test(gradle)) throw new Error(`with-release-signing: ${pattern} not found in android/app/build.gradle`);
    gradle = gradle.replace(pattern, replace);
  }
  return gradle;
}

module.exports = config => withAppBuildGradle(config, result => {
  if (result.modResults.language !== 'groovy') throw new Error('with-release-signing expects a Groovy build.gradle');
  result.modResults.contents = apply(result.modResults.contents);
  return result;
});
module.exports.apply = apply;

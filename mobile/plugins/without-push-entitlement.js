// The reminders are local notifications (src/reminders-native.ts): no push. expo-notifications' own plugin is not
// listed, but should anything add the « aps-environment » entitlement, it goes: the app's provisioning profile has no
// Push Notifications capability and a signed build would fail with it (the credentials are frozen, ios-testflight.yml).
const { withEntitlementsPlist } = require('@expo/config-plugins');

module.exports = config => withEntitlementsPlist(config, result => {
  delete result.modResults['aps-environment'];
  return result;
});

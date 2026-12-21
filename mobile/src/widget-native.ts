import { Platform } from 'react-native';
import { ExtensionStorage } from '@bacons/apple-targets';
import { WidgetData, widgetText } from './widget';

// Written in the app's group (group.Fr.paceforge.mobile, app.json and targets/widget), then the widget is redrawn.
// iPhone only; elsewhere nothing.
export const APP_GROUP = 'group.Fr.paceforge.mobile';
let last = '';

export function writeWidget(data: WidgetData): void {
  if (Platform.OS !== 'ios') return;
  const text = widgetText(data);
  if (text === last) return;
  new ExtensionStorage(APP_GROUP).set('widget', text);
  ExtensionStorage.reloadWidget();
  last = text;
}

/** Signing out or another account: the widget forgets the rings it showed. */
export function clearWidget(): void {
  if (Platform.OS !== 'ios') return;
  new ExtensionStorage(APP_GROUP).remove('widget');
  ExtensionStorage.reloadWidget();
  last = '';
}

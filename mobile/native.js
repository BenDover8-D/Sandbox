// Мост между приложением и телефоном. Собирается в www/native.js.
import { App } from '@capacitor/app';
import { Share } from '@capacitor/share';
import { LocalNotifications } from '@capacitor/local-notifications';
import { TextToSpeech } from '@capacitor-community/text-to-speech';

const DAYS = 30;
window.glasNative = {
  async share(text) {
    try { await Share.share({ text }); } catch (e) { if (!/cancel/i.test(e.message)) throw e; }
  },
  hasRussian: async () => (await TextToSpeech.isLanguageSupported({ lang: 'ru-RU' })).supported,
  speak: text => TextToSpeech.speak({ text, lang: 'ru-RU', rate: 0.9, category: 'playback' }),
  hush: () => TextToSpeech.stop().catch(() => {}),
  /** at: "08:00" или null. false, если уведомления запрещены. */
  async daily(at, verses) {
    if (at) {
      let { display } = await LocalNotifications.checkPermissions();
      if (display.startsWith('prompt')) ({ display } = await LocalNotifications.requestPermissions());
      if (display !== 'granted') return false;
    }
    await LocalNotifications.cancel({ notifications: Array.from({ length: DAYS }, (_, i) => ({ id: i + 1 })) });
    if (!at) return true;
    const [h, m] = at.split(':').map(Number), now = new Date();
    const first = new Date(now.getFullYear(), now.getMonth(), now.getDate(), h, m) > now ? 0 : 1;
    await LocalNotifications.schedule({
      notifications: verses.slice(0, DAYS).map((v, i) => ({
        id: i + 1, title: v.title, body: v.body, largeBody: v.body, extra: { hash: v.hash },
        isExactNotification: false, // точность до минуты не нужна, лишнее разрешение не просим
        schedule: { at: new Date(now.getFullYear(), now.getMonth(), now.getDate() + first + i, h, m) },
      })),
    });
    return true;
  },
  ready({ open, back }) {
    LocalNotifications.addListener('localNotificationActionPerformed', e => {
      const hash = e.notification.extra?.hash;
      if (hash) open(hash);
    });
    App.addListener('backButton', ({ canGoBack }) => {
      if (back()) return;
      if (canGoBack) history.back(); else App.minimizeApp();
    });
  },
};

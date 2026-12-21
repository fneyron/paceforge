import SwiftUI
import WidgetKit

// PaceForge's widget: Santé's three rings of the morning and the day's Coaching session, as the app last read them
// (mobile/src/widget.ts writes them in the app's group). Nothing here reads the network or HealthKit.

private let appGroup = "group.Fr.paceforge.mobile"
private let storeKey = "widget"

struct Dial: Codable, Hashable {
    let key: String
    let label: String
    let value: String
    let unit: String
    let fill: Double
}

struct Payload: Codable {
    let day: String
    let dials: [Dial]
    let today: String
    let done: Bool
}

struct PFEntry: TimelineEntry {
    let date: Date
    let payload: Payload?

    /// Written today (the phone's day): a payload of another day is not this morning's.
    var fresh: Bool {
        guard let p = payload else { return false }
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return p.day == f.string(from: date)
    }
}

private func readPayload() -> Payload? {
    guard let text = UserDefaults(suiteName: appGroup)?.string(forKey: storeKey),
          let data = text.data(using: .utf8) else { return nil }
    return try? JSONDecoder().decode(Payload.self, from: data)
}

private let sample = Payload(day: "", dials: [
    Dial(key: "sommeil", label: "Sommeil", value: "96", unit: "%", fill: 0.96),
    Dial(key: "recup", label: "Récupération", value: "100", unit: "%", fill: 1),
    Dial(key: "entrainement", label: "Entraînement", value: "65", unit: "%", fill: 0.65),
], today: "Aujourd'hui : Footing 45 min", done: false)

struct Provider: TimelineProvider {
    func placeholder(in context: Context) -> PFEntry { PFEntry(date: Date(), payload: sample) }

    func getSnapshot(in context: Context, completion: @escaping (PFEntry) -> Void) {
        completion(PFEntry(date: Date(), payload: context.isPreview ? sample : (readPayload() ?? sample)))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<PFEntry>) -> Void) {
        let now = Date()
        let entry = PFEntry(date: now, payload: readPayload())
        // the app reloads the widget each time it writes; past midnight the day's line is no longer today's
        let midnight = Calendar.current.startOfDay(for: now.addingTimeInterval(86400))
        let midnightEntry = PFEntry(date: midnight, payload: entry.payload)
        completion(Timeline(entries: [entry, midnightEntry], policy: .after(midnight.addingTimeInterval(3600))))
    }
}

private func ringColor(_ key: String) -> Color {
    switch key {
    case "sommeil": return Color("sommeil")
    case "recup": return Color("recup")
    default: return Color("entrainement")
    }
}

struct Ring: View {
    let dial: Dial
    let size: CGFloat
    let showLabel: Bool

    var body: some View {
        VStack(spacing: 4) {
            ZStack {
                Circle().stroke(Color("track"), lineWidth: size * 0.12)
                Circle()
                    .trim(from: 0, to: max(0, min(1, dial.fill)))
                    .stroke(ringColor(dial.key), style: StrokeStyle(lineWidth: size * 0.12, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                HStack(alignment: .firstTextBaseline, spacing: 0) {
                    Text(dial.value).font(.system(size: size * 0.3, weight: .bold, design: .rounded))
                    Text(dial.unit).font(.system(size: size * 0.16, weight: .semibold, design: .rounded))
                }
                .minimumScaleFactor(0.5)
                .lineLimit(1)
                .padding(.horizontal, size * 0.14)
            }
            .frame(width: size, height: size)
            if showLabel {
                Text(dial.label).font(.caption2.weight(.semibold)).lineLimit(1).minimumScaleFactor(0.7)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(dial.label) \(dial.value) \(dial.unit)")
    }
}

struct PFWidgetView: View {
    @Environment(\.widgetFamily) var family
    let entry: PFEntry

    private var dials: [Dial] { entry.fresh ? (entry.payload?.dials ?? []) : [] }
    private var today: String { entry.fresh ? (entry.payload?.today ?? "") : "" }
    private var empty: String { entry.payload == nil ? "Ouvre PaceForge pour voir ta forme." : "Ouvre PaceForge pour ta forme du jour." }

    var body: some View {
        switch family {
        case .accessoryInline:
            Text(today.isEmpty ? dials.map { "\($0.value)\($0.unit)" }.joined(separator: " · ") : today)
        case .accessoryRectangular:
            VStack(alignment: .leading, spacing: 2) {
                if !dials.isEmpty {
                    Text(dials.map { "\($0.value)\($0.unit)" }.joined(separator: " · ")).font(.headline)
                }
                Text(today.isEmpty ? (dials.isEmpty ? empty : "Santé du jour") : today)
                    .font(.caption).lineLimit(2)
            }
        case .systemMedium:
            VStack(alignment: .leading, spacing: 10) {
                if dials.isEmpty {
                    Text(empty).font(.subheadline)
                } else {
                    HStack(spacing: 14) {
                        ForEach(dials, id: \.self) { Ring(dial: $0, size: 62, showLabel: true).frame(maxWidth: .infinity) }
                    }
                }
                if !today.isEmpty {
                    Text(today).font(.subheadline.weight(.semibold)).foregroundStyle(Color.accentColor).lineLimit(1)
                }
            }
        default:
            VStack(alignment: .leading, spacing: 8) {
                if dials.isEmpty {
                    Text(empty).font(.footnote)
                } else {
                    HStack(spacing: 6) {
                        ForEach(dials, id: \.self) { Ring(dial: $0, size: 40, showLabel: false) }
                    }
                }
                Spacer(minLength: 0)
                if !today.isEmpty {
                    Text(today).font(.caption.weight(.semibold)).foregroundStyle(Color.accentColor).lineLimit(3)
                }
            }
        }
    }
}

struct PaceForgeWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "PaceForgeWidget", provider: Provider()) { entry in
            PFWidgetView(entry: entry)
                .containerBackground(Color("$widgetBackground"), for: .widget)
                .widgetURL(URL(string: (entry.fresh && !(entry.payload?.today ?? "").isEmpty) ? "paceforge://coaching" : "paceforge://health"))
        }
        .configurationDisplayName("PaceForge")
        .description("Tes trois anneaux du matin et ta séance du jour.")
        .supportedFamilies([.systemSmall, .systemMedium, .accessoryRectangular, .accessoryInline])
    }
}

@main
struct PaceForgeWidgets: WidgetBundle {
    var body: some Widget {
        PaceForgeWidget()
    }
}

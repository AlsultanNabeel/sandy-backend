import Foundation

/// What he typed in the first run and where he was, until it is saved: the app closed in the
/// middle opens there again.
struct OnboardingDraft: Codable, Equatable {
    var page = 0
    var name = ""
    var interests: [String] = []

    private static let key = "onboarding.draft"

    static func load(userId: String?) -> OnboardingDraft? {
        DiskCache.load(OnboardingDraft.self, key: key, userId: userId)
    }

    func save(userId: String?) {
        DiskCache.save(self, key: Self.key, userId: userId)
    }

    static func forget(userId: String?) {
        DiskCache.remove(key: key, userId: userId)
    }
}

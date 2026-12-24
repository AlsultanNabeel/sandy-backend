import Photos
import UIKit

/// Saves a picture to the phone's own Photos and says whether it is there: a permission he
/// refused, or a full phone, is a no.
enum PhotoSaver {
    /// What the phone does; tests answer for it.
    static var write: (UIImage) async -> Bool = { image in
        guard await PHPhotoLibrary.requestAuthorization(for: .addOnly) != .denied else { return false }
        do {
            try await PHPhotoLibrary.shared().performChanges {
                PHAssetChangeRequest.creationRequestForAsset(from: image)
            }
            return true
        } catch { return false }
    }

    static func save(_ image: UIImage) async -> Bool { await write(image) }
}

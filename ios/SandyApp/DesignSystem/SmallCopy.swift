import UIKit

extension UIImage {
    /// A copy whose shortest side is `shortest` pixels (never enlarged), decoded and made off the
    /// main thread: a whole photo drawn small is decoded as it comes on screen, and the scroll waits.
    nonisolated func smallCopy(shortest: CGFloat) async -> UIImage? {
        // In pixels, whatever scale the picture came with.
        let pixels = CGSize(width: size.width * scale, height: size.height * scale)
        let side = min(pixels.width, pixels.height)
        guard side > shortest else { return await byPreparingForDisplay() }
        let share = shortest / side
        return await byPreparingThumbnail(ofSize: CGSize(width: (pixels.width * share).rounded(),
                                                         height: (pixels.height * share).rounded()))
    }
}

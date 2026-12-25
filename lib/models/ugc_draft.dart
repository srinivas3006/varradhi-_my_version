import 'dart:io';

/// Upload states for UGC submission & media transmission.
enum UgcUploadStatus {
  idle,
  preparing,
  submitting,
  uploading,
  completed,
  failed,
  cancelled,

  /// The backend (or the local cache) says the UGC mobile is not verified.
  /// The screen opens phone verification and retries the submit.
  verificationRequired,
}

/// Persistent model representing an in-progress or recoverable UGC draft.
class UgcDraft {
  final String title;
  final String description;
  final String category;
  final String type; // 'IMAGE' or 'VIDEO'
  final List<String> filePaths;
  final String? submissionId;
  final DateTime? unconfirmedSubmitAt;
  final bool mediaAttemptPending;
  final String? ownerId;
  final UgcUploadStatus uploadStatus;
  final String? locationLat;
  final String? locationLon;
  final String? district;
  final String? stateName;
  final String? village;
  final String? subdistrict;

  /// The reporter corrected the place by hand; restore it as typed rather
  /// than taking the app location again.
  final bool locationEdited;
  final String? mobile;
  final DateTime updatedAt;

  UgcDraft({
    required this.title,
    required this.description,
    required this.category,
    required this.type,
    required this.filePaths,
    this.submissionId,
    this.unconfirmedSubmitAt,
    this.mediaAttemptPending = false,
    this.ownerId,
    this.uploadStatus = UgcUploadStatus.idle,
    this.locationLat,
    this.locationLon,
    this.district,
    this.stateName,
    this.village,
    this.subdistrict,
    this.locationEdited = false,
    this.mobile,
    DateTime? updatedAt,
  }) : updatedAt = updatedAt ?? DateTime.now();

  bool get needsRecovery =>
      unconfirmedSubmitAt != null || (submissionId?.isNotEmpty ?? false);

  bool get hasContent =>
      title.trim().isNotEmpty ||
      description.trim().isNotEmpty ||
      filePaths.isNotEmpty;

  UgcDraft copyWith({
    String? title,
    String? description,
    String? category,
    String? type,
    List<String>? filePaths,
    String? submissionId,
    UgcUploadStatus? uploadStatus,
    String? locationLat,
    String? locationLon,
    String? district,
    String? stateName,
    String? mobile,
    DateTime? updatedAt,
  }) {
    return UgcDraft(
      title: title ?? this.title,
      description: description ?? this.description,
      category: category ?? this.category,
      type: type ?? this.type,
      filePaths: filePaths ?? this.filePaths,
      submissionId: submissionId ?? this.submissionId,
      unconfirmedSubmitAt: unconfirmedSubmitAt,
      mediaAttemptPending: mediaAttemptPending,
      ownerId: ownerId,
      uploadStatus: uploadStatus ?? this.uploadStatus,
      locationLat: locationLat ?? this.locationLat,
      locationLon: locationLon ?? this.locationLon,
      district: district ?? this.district,
      stateName: stateName ?? this.stateName,
      village: village,
      subdistrict: subdistrict,
      locationEdited: locationEdited,
      mobile: mobile ?? this.mobile,
      updatedAt: updatedAt ?? DateTime.now(),
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'title': title,
      'description': description,
      'category': category,
      'type': type,
      'filePaths': filePaths,
      'submissionId': submissionId,
      'unconfirmedSubmitAt': unconfirmedSubmitAt?.toIso8601String(),
      'mediaAttemptPending': mediaAttemptPending,
      'ownerId': ownerId,
      'uploadStatus': uploadStatus.name,
      'locationLat': locationLat,
      'locationLon': locationLon,
      'district': district,
      'stateName': stateName,
      'village': village,
      'subdistrict': subdistrict,
      'locationEdited': locationEdited,
      'mobile': mobile,
      'updatedAt': updatedAt.toIso8601String(),
    };
  }

  factory UgcDraft.fromJson(Map<String, dynamic> json) {
    UgcUploadStatus status = UgcUploadStatus.idle;
    final statusName = json['uploadStatus']?.toString();
    if (statusName != null) {
      for (final s in UgcUploadStatus.values) {
        if (s.name == statusName) {
          status = s;
          break;
        }
      }
    }

    final rawPaths = json['filePaths'];
    final List<String> paths = rawPaths is List
        ? rawPaths.map((p) => p.toString()).toList()
        : <String>[];

    return UgcDraft(
      title: json['title']?.toString() ?? '',
      description: json['description']?.toString() ?? '',
      category: json['category']?.toString() ?? 'Local',
      type: json['type']?.toString() ?? 'IMAGE',
      filePaths: paths,
      submissionId: json['submissionId']?.toString(),
      unconfirmedSubmitAt:
          DateTime.tryParse(json['unconfirmedSubmitAt']?.toString() ?? ''),
      mediaAttemptPending: json['mediaAttemptPending'] == true,
      ownerId: json['ownerId']?.toString(),
      uploadStatus: status,
      locationLat: json['locationLat']?.toString(),
      locationLon: json['locationLon']?.toString(),
      district: json['district']?.toString(),
      stateName: json['stateName']?.toString(),
      village: json['village']?.toString(),
      subdistrict: json['subdistrict']?.toString(),
      locationEdited: json['locationEdited'] == true,
      mobile: json['mobile']?.toString(),
      updatedAt: DateTime.tryParse(json['updatedAt']?.toString() ?? '') ??
          DateTime.now(),
    );
  }

  /// Verifies which media files referenced in the draft still exist on disk.
  /// Returns a list of paths that are missing/deleted.
  Future<List<String>> findMissingFiles() async {
    final List<String> missing = [];
    for (final path in filePaths) {
      final exists = await File(path).exists();
      if (!exists) {
        missing.add(path);
      }
    }
    return missing;
  }
}

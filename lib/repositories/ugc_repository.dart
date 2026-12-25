import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import '../core/errors/app_exception.dart';
import '../core/network/api_response.dart';
import '../core/network/dio_client.dart';
import '../core/utils/log_safe.dart';
import '../models/news_article.dart';
import '../models/unified_feed_item.dart';
import '../services/api_service.dart';

/// Production UgcRepository managing:
/// - UGC feed data retrieval and cursor pagination
/// - Domain model transformation (UnifiedFeedItem -> NewsArticle)
/// - Submission data retrieval
/// - Safe error handling
class UgcRepository {
  UgcRepository({ApiClient? apiClient})
      : _api = apiClient ?? ApiClient.instance;

  static final UgcRepository instance = UgcRepository();

  // ignore: unused_field
  final ApiClient _api;

  /// Fetches UGC feed items transformed cleanly into NewsArticle domain models.
  Future<ApiResponse<List<NewsArticle>>> getUgcFeed({
    String? cursor,
    int pageSize = 20,
    String? state,
    String? district,
    String? subdistrict,
    String? village,
    String? scope,
  }) async {
    try {
      final response = await ApiService.instance.getUgcFeed(
        cursor: cursor,
        pageSize: pageSize,
        state: state,
        district: district,
        subdistrict: subdistrict,
        village: village,
        scope: scope,
      );

      final unifiedItems = response.data ?? [];
      final articles =
          unifiedItems.map((u) => _mapUnifiedToArticle(u)).toList();

      return ApiResponse<List<NewsArticle>>(
        data: articles,
        meta: response.meta,
        errors: response.errors,
        apiError: response.apiError,
        nextCursor: response.nextCursor,
        statusCode: response.statusCode,
      );
    } on AppException {
      rethrow;
    } catch (e) {
      debugPrint(
          '[UgcRepository] Error fetching UGC feed: ${LogSafe.scrub(e)}');
      throw ApiException('UGC డేటాను లోడ్ చేయడం విఫలమైంది.');
    }
  }

  /// Transforms backend UnifiedFeedItem into domain NewsArticle.
  NewsArticle _mapUnifiedToArticle(UnifiedFeedItem u) {
    return u.toArticle();
  }

  /// Submits citizen post data.
  Future<Map<String, dynamic>> submitPost(Map<String, dynamic> data) async {
    try {
      return await ApiService.instance.submitUgc(data);
    } on DioException {
      // Keep the backend's errors.message ("Mobile number is not verified.",
      // "Daily upload limit reached." …) — the controller acts on it.
      rethrow;
    } on AppException {
      rethrow;
    } catch (e) {
      debugPrint(
          '[UgcRepository] Error submitting UGC post: ${LogSafe.scrub(e)}');
      throw ApiException(
          'వార్తను సమర్పించడం విఫలమైంది. దయచేసి మళ్ళీ ప్రయత్నించండి.');
    }
  }

  /// After a submit whose outcome is unknown (timeout, dropped connection),
  /// finds the submission it may have created: same title, created since
  /// [since]. Returns its id, or null if none. Throws when My Submissions
  /// cannot be read — the caller must not re-POST blindly then.
  ///
  /// POST /submit/ is not idempotent (handover §8), so this check comes
  /// before any second attempt.
  Future<String?> findRecentSubmission({
    required String title,
    required DateTime since,
  }) async {
    final wanted = title.trim();
    final matches = <String>{};
    final cursors = <String>{};
    String? cursor;
    // Search every status: a submission may already have been moderated.
    // Bound work and fail closed if the complete result cannot be inspected.
    for (var i = 0; i < 100; i++) {
      final page = await ApiService.instance.getReporterSubmissionsPage(
          pageSize: 20, cursor: cursor, strict: true);
      for (final post in page.posts) {
        if (post.id.isNotEmpty &&
            post.caption.trim() == wanted &&
            !post.submittedAt.isBefore(since) &&
            !post.submittedAt.isAfter(since.add(const Duration(minutes: 4)))) {
          matches.add(post.id);
        }
      }
      if (matches.length > 1) {
        throw StateError(
            'Multiple possible submissions; manual review needed.');
      }
      cursor = page.nextCursor;
      if (cursor == null || cursor.isEmpty) {
        return matches.isEmpty ? null : matches.single;
      }
      if (!cursors.add(cursor)) break;
    }
    throw StateError('Could not inspect all submissions.');
  }

  /// Uploads a single media file associated with a submission.
  Future<Map<String, dynamic>> uploadMedia({
    required String submissionId,
    required String mobile,
    required String mediaType,
    required String filePath,
    ProgressCallback? onSendProgress,
    CancelToken? cancelToken,
  }) async {
    try {
      return await ApiService.instance.uploadMedia(
        submissionId: submissionId,
        mobile: mobile,
        mediaType: mediaType,
        filePath: filePath,
        onSendProgress: onSendProgress,
        cancelToken: cancelToken,
      );
    } on DioException {
      rethrow;
    } on AppException {
      rethrow;
    } catch (e) {
      debugPrint('[UgcRepository] Error uploading media: ${LogSafe.scrub(e)}');
      throw ApiException(
          'మీడియాను అప్‌లోడ్ చేయడం విఫలమైంది. దయచేసి మళ్ళీ ప్రయత్నించండి.');
    }
  }

  /// Uploads a batch of media files associated with a submission.
  Future<Map<String, dynamic>> uploadMediaBatch({
    required String submissionId,
    required String mobile,
    required List<String> filePaths,
    required List<String> mediaTypes,
    ProgressCallback? onSendProgress,
    CancelToken? cancelToken,
  }) async {
    try {
      return await ApiService.instance.uploadMediaBatch(
        submissionId: submissionId,
        mobile: mobile,
        filePaths: filePaths,
        mediaTypes: mediaTypes,
        onSendProgress: onSendProgress,
        cancelToken: cancelToken,
      );
    } on DioException {
      rethrow;
    } on AppException {
      rethrow;
    } catch (e) {
      debugPrint(
          '[UgcRepository] Error uploading media batch: ${LogSafe.scrub(e)}');
      throw ApiException(
          'మీడియా ఫైళ్లను అప్‌లోడ్ చేయడం విఫలమైంది. దయచేసి మళ్ళీ ప్రయత్నించండి.');
    }
  }
}
